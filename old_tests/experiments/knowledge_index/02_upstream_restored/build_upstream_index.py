"""Build knowledge using the upstream configuration and its native loader behavior."""

import contextlib
import json
import os
import sys
from collections import Counter
from pathlib import Path

if not __package__:
    sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

from prepare_runtime import prepare_runtime
from knowledge_index.ada_runtime import ROOT, ADA, EXPERT_FILES, digest, write_json, validate_public_corpus
from result_paths import UPSTREAM_INDEX_RESULTS


def rows(documents, metadatas):
    return Counter((text, json.dumps(metadata, sort_keys=True, ensure_ascii=False))
                   for text, metadata in zip(documents, metadatas))


def main():
    runtime = prepare_runtime()
    os.chdir(runtime)
    sys.path.insert(0, str(runtime))
    import configs
    import yaml
    from server.knowledge_base.utils import KnowledgeFile, make_text_splitter
    from server.knowledge_base.migrate import create_tables
    from server.knowledge_base.kb_service.base import KBServiceFactory

    source_config = yaml.safe_load((runtime / "multiagents/agent_conf/config.yaml").read_text())
    current_config = yaml.safe_load((runtime / "multiagents/agent_conf/config_reproduction.yaml").read_text())
    source_config["llm_type"] = current_config["llm_type"]
    assert source_config == current_config
    assert configs.EMBEDDING_MODEL == ADA
    assert configs.TEXT_SPLITTER_NAME == "ChineseRecursiveTextSplitter"
    assert configs.EMBEDDING_DEVICE == configs.LLM_DEVICE == "auto"
    assert configs.CHUNK_SIZE == configs.OVERLAP_SIZE == 50

    splitter = make_text_splitter()
    corpus = {}
    files = {}
    for expert, name in EXPERT_FILES.items():
        file = KnowledgeFile(filename=f"{name}.json", knowledge_base_name=expert)
        docs = file.file2text(text_splitter=splitter)
        assert docs
        corpus[expert] = {"documents": [doc.page_content for doc in docs],
                          "metadatas": [doc.metadata for doc in docs]}
        files[expert] = file
    proof, _ = validate_public_corpus(corpus)
    corpus_path = UPSTREAM_INDEX_RESULTS / "upstream-index-corpus.json"
    write_json(corpus_path, corpus)
    write_json(UPSTREAM_INDEX_RESULTS / "upstream-index-public-proof.json", proof)
    os.environ["DBOT_EMBEDDING_CORPUS"] = str(corpus_path)
    from knowledge_index.ada_runtime import install_audit
    audited = install_audit(UPSTREAM_INDEX_RESULTS / "upstream-index-api-calls.json")
    create_tables()
    counts = {}
    for expert in EXPERT_FILES:
        service = KBServiceFactory.get_service(expert, "chromadb")
        existing = service.chroma.get(include=["documents", "metadatas"])
        if not existing["ids"]:
            service.create_kb()
            service.add_doc(kb_file=files[expert], not_refresh_vs_cache=True)
        actual = service.chroma.get(include=["documents", "metadatas"])
        assert rows(actual["documents"], actual["metadatas"]) == rows(
            corpus[expert]["documents"], corpus[expert]["metadatas"])
        assert service.chroma._collection.count() > 0
        assert KBServiceFactory.get_service_by_name(expert, "chromadb").embed_model == ADA
        counts[expert] = len(actual["ids"])
        print(json.dumps({"expert": expert, "chunks": counts[expert]}),
              file=sys.__stdout__, flush=True)

    report = {
        "ok": True, "runtime": str(runtime), "embedding_model": configs.EMBEDDING_MODEL,
        "configured_splitter": configs.TEXT_SPLITTER_NAME,
        "effective_splitter": type(splitter).__name__,
        "native_fallback_used": type(splitter).__name__ != configs.TEXT_SPLITTER_NAME,
        "chunk_size": configs.CHUNK_SIZE, "chunk_overlap": configs.OVERLAP_SIZE,
        "collection_counts": counts, "total_chunks": sum(counts.values()),
        "agent_config_equal_except_authorized_model": True,
        "main_agent_temperatures": {item["name"]: item["llm"]["temperature"]
                                    for item in current_config["agents"]},
        "embedding_device": configs.EMBEDDING_DEVICE, "llm_device": configs.LLM_DEVICE,
        "embedding_response_cache_enabled": False,
        "embedding_api_calls": len(audited.calls),
        "embedding_api_tokens": sum(call["usage"]["total_tokens"] for call in audited.calls),
        "chat_completion_calls": 0,
    }
    write_json(UPSTREAM_INDEX_RESULTS / "upstream-index-status.json", report)
    print(json.dumps(report, indent=2), file=sys.__stdout__, flush=True)


if __name__ == "__main__":
    log_path = UPSTREAM_INDEX_RESULTS / "upstream-index-build.log"
    log_path.parent.mkdir(parents=True, exist_ok=True)
    try:
        with log_path.open("w", encoding="utf-8") as log, contextlib.redirect_stdout(log):
            main()
    except Exception as error:
        import traceback
        with log_path.open("a", encoding="utf-8") as log:
            traceback.print_exc(file=log)
        print(json.dumps({"ok": False, "error_type": type(error).__name__,
                          "log": str(log_path.relative_to(ROOT))}), file=sys.stderr)
        raise SystemExit(1)
