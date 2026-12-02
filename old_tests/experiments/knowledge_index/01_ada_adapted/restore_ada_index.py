"""Build a separate Ada index from exactly the existing public knowledge chunks."""

import json
import os
import shutil
import sys
from pathlib import Path

if not __package__:
    sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

from prepare_runtime import prepare_runtime
from knowledge_index.ada_runtime import ROOT, ADA, CACHE, EXPERT_FILES, digest, write_json, validate_public_corpus
from result_paths import ADA_INDEX_RESULTS


def index_fingerprint(snapshot):
    return digest(sorted(zip(snapshot["ids"], snapshot["documents"],
                             snapshot["metadatas"], snapshot["embeddings"])))


def main():
    runtime = prepare_runtime()
    os.chdir(runtime)
    sys.path.insert(0, str(runtime))
    import configs
    import chromadb
    assert configs.EMBEDDING_MODEL == ADA
    source = chromadb.PersistentClient(path=str(runtime / "chroma_db"))
    corpus = {name: source.get_collection(name).get(include=["documents", "metadatas", "embeddings"])
              for name in EXPERT_FILES}
    original = {name: index_fingerprint(item) for name, item in corpus.items()}
    proof, _ = validate_public_corpus(corpus)
    write_json(ADA_INDEX_RESULTS / "ada-index-corpus.json", {
        name: {key: item[key] for key in ("ids", "documents", "metadatas")}
        for name, item in corpus.items()})
    write_json(ADA_INDEX_RESULTS / "ada-index-public-proof.json", proof)
    seed = ROOT / ".runtime/retrieval-model-comparison/ada-default-control-20261113/embedding-cache.json"
    if not CACHE.exists() and seed.exists():
        CACHE.parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(seed, CACHE)

    from knowledge_index.ada_runtime import install_audit
    from server.knowledge_base.kb_service.base import KBServiceFactory
    import numpy as np
    audited = install_audit(ADA_INDEX_RESULTS / "ada-index-api-calls.json")
    counts = {}
    for name in EXPERT_FILES:
        service = KBServiceFactory.get_service(name, "chromadb")
        current = service.chroma.get(include=["documents", "metadatas", "embeddings"])
        if not current["ids"]:
            service.chroma.add_texts(corpus[name]["documents"],
                                    metadatas=corpus[name]["metadatas"], ids=corpus[name]["ids"])
        actual = service.chroma.get(include=["documents", "metadatas", "embeddings"])
        for key in ("ids", "documents", "metadatas"):
            expected = dict(zip(corpus[name]["ids"], corpus[name][key]))
            assert expected == dict(zip(actual["ids"], actual[key]))
        vectors = np.asarray(actual["embeddings"])
        assert vectors.shape[1] == 1536
        assert np.max(np.abs(np.linalg.norm(vectors, axis=1) - 1)) < 1e-4
        counts[name] = len(actual["ids"])
        print(json.dumps({"expert": name, "ada_chunks": counts[name]}), flush=True)
    assert sum(counts.values()) == 615
    for name in EXPERT_FILES:
        assert index_fingerprint(source.get_collection(name).get(
            include=["documents", "metadatas", "embeddings"])) == original[name], name
    # Keep name-based loading consistent with the restored default model.
    for name in EXPERT_FILES:
        service = KBServiceFactory.get_service(name, "chromadb")
        service.create_kb()
        assert KBServiceFactory.get_service_by_name(name, "chromadb").embed_model == ADA
    report = {"ok": True, "embedding_model": ADA, "collection_counts": counts,
              "index_path": configs.kbs_config["chromadb"]["persist_directory"],
              "source_mpnet_index_unchanged": True, "same_chunks_and_metadata": True,
              "registry_embedding_model": ADA,
              "embedding_api_calls": len(audited.calls), "embedding_cache_hits": audited.cache_hits,
              "embedding_api_tokens": sum(call["usage"]["total_tokens"] for call in audited.calls),
              "chat_completion_calls": 0}
    write_json(ADA_INDEX_RESULTS / "ada-index-status.json", report)
    print(json.dumps(report, indent=2))


if __name__ == "__main__":
    try:
        main()
    except Exception as error:
        if isinstance(error, AssertionError):
            import traceback
            traceback.print_exc()
        print(json.dumps({"ok": False, "error_type": type(error).__name__,
                          "http_status": getattr(error, "status_code", None)}), file=sys.stderr)
        raise SystemExit(1)
