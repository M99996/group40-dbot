"""Compare the original Ada model with MPNet through unchanged native retrieval."""

import argparse
import contextlib
import hashlib
import json
import os
import subprocess
import sys
import time
from datetime import datetime, timezone
from pathlib import Path

import numpy as np
if not __package__:
    sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

from result_paths import CASE2_ANALYSIS, CASE2_PREPARE, ROOT, case2_run_directory

RUNTIME = ROOT / ".runtime/DB-GPT"
INPUT = case2_run_directory("20261105T201559128404Z") / "input.json"
ADA = "text-embedding-ada-002"
EXPERTS = ("CpuExpert", "QueryExpert")
METRIC_QUERY = "['node_procs_running', 'node_procs_blocked', 'node_entropy_available_bits', 'node_load1']"
ALLOWED_QUERIES = (METRIC_QUERY, "workload")


def write_json(path, value):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(value, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")


def digest(value):
    return hashlib.sha256(json.dumps(value, sort_keys=True).encode()).hexdigest()


def corpus_rows(snapshot, include_vectors=False):
    fields = [snapshot["ids"], snapshot["documents"], snapshot["metadatas"]]
    if include_vectors:
        fields.append(snapshot["embeddings"])
    return sorted(zip(*fields))


def guarded_hashes():
    relative = (
        "configs/model_config.py", "configs/kb_config.py", "configs/diagnose_config.py",
        "multiagents/tools/metric_monitor/anomaly_analysis.py",
        "server/knowledge_base/kb_doc_api.py", "server/knowledge_base/utils.py",
        "server/knowledge_base/kb_service/base.py",
        "server/knowledge_base/kb_service/chroma_kb_service.py",
    )
    paths = [RUNTIME / item for item in relative]
    paths += [ROOT / "third_party/DB-GPT" / item for item in relative[3:]]
    return {str(path.relative_to(ROOT)): hashlib.sha256(path.read_bytes()).hexdigest()
            for path in paths}


def verify_public_inputs(corpus):
    proof = []
    for expert, name in zip(EXPERTS, ("cpu", "query")):
        public = json.loads((ROOT / ".runtime/public-upstream" / f"{name}.json").read_text())
        local = json.loads((ROOT / "third_party/DB-GPT/knowledge_base" / expert /
                            "content" / f"{name}.json").read_text())
        assert public == local
        public_metrics = [row["metrics"] for row in public]
        for text in corpus[expert]["documents"]:
            assert any(text in metrics for metrics in public_metrics)
        proof.append({"expert": expert, "chunks": len(corpus[expert]["documents"]),
                      "matches_public_upstream": True,
                      "public_metrics_sha256": digest(public_metrics),
                      "url": "https://github.com/TsinghuaDatabaseGroup/DB-GPT/blob/"
                             "73cb3297fae0823c4bf8c3451513f7dbd3961f4b/knowledge_base/"
                             f"{expert}/content/{name}.json"})
    return {"sources": proof, "allowed_queries": ALLOWED_QUERIES,
            "api_destination": "https://api.openai.com/v1/embeddings",
            "only_public_metrics_and_generic_queries": True}


class AuditedEmbeddingAPI:
    """Cache exact native requests and record usage without logging credentials."""

    def __init__(self, resource, cache_path, journal_path, allowed_inputs):
        self.resource = resource
        self.cache_path = cache_path
        self.journal_path = journal_path
        self.cache = json.loads(cache_path.read_text()) if cache_path.exists() else {}
        self.calls = json.loads(journal_path.read_text()) if journal_path.exists() else []
        self.cache_hits = 0
        self.allowed_inputs = allowed_inputs

    def create(self, **parameters):
        if parameters.get("model") != ADA:
            raise RuntimeError("The control must use the original Ada model.")
        # Reject any token sequence outside the verified public text allowlist.
        if not all(tuple(item) in self.allowed_inputs for item in parameters["input"]):
            raise RuntimeError("An embedding input is not verified public text.")
        key = digest(parameters)
        if key in self.cache:
            self.cache_hits += 1
            return self.cache[key]
        if len(self.calls) >= 12:
            raise RuntimeError("The embedding request limit was reached.")
        started = time.monotonic()
        try:
            response = self.resource.create(**parameters)
        except Exception as error:
            self.calls.append({"ok": False, "error_type": type(error).__name__,
                               "http_status": getattr(error, "status_code", None)})
            write_json(self.journal_path, self.calls)
            raise
        payload = response.model_dump()
        if payload["model"] not in (ADA, ADA + "-v2"):
            raise RuntimeError("The response model does not match Ada.")
        self.cache[key] = payload
        self.calls.append({"ok": True, "requested_model": ADA,
                           "response_model": payload["model"],
                           "input_items": len(parameters["input"]),
                           "usage": payload["usage"],
                           "request_id": getattr(response, "_request_id", None),
                           "seconds": round(time.monotonic() - started, 3)})
        write_json(self.cache_path, self.cache)
        write_json(self.journal_path, self.calls)
        print(f"Ada embedding request {len(self.calls)} completed.",
              file=sys.__stdout__, flush=True)
        return payload


def run_phase(phase, output):
    os.chdir(RUNTIME)
    sys.path.insert(0, str(RUNTIME))
    sys.argv = ["compare_retrieval_embeddings.py", "--anomaly_file", str(INPUT),
                "--config_file", "config_reproduction.yaml"]
    import configs

    original_store = str(RUNTIME / "chroma_db")
    adapter = None
    if phase == "mpnet":
        configs.EMBEDDING_MODEL = "all-mpnet-base-v2"
        configs.MODEL_PATH["embed_model"][configs.EMBEDDING_MODEL] = os.environ.get(
            "DBOT_SENTENCE_MODEL", "sentence-transformers/all-mpnet-base-v2")
        configs.kbs_config["chromadb"]["persist_directory"] = original_store
    if phase == "ada":
        from dotenv import load_dotenv
        load_dotenv(ROOT / ".env", override=True)
        key = os.environ.get("OPENAI_API_KEY")
        if not key:
            raise RuntimeError("The locally configured API key is missing.")
        # Override only this process; native source and configuration files stay intact.
        configs.EMBEDDING_MODEL = ADA
        configs.MODEL_PATH["embed_model"][ADA] = key
        isolated_store = ROOT / ".runtime/retrieval-model-comparison" / output.name / "chroma_db"
        configs.kbs_config["chromadb"]["persist_directory"] = str(isolated_store)

    from server.knowledge_base.kb_service.base import KBServiceFactory
    from multiagents.tools.metrics import current_diag_time
    from multiagents.tools.metric_monitor import anomaly_analysis
    from multiagents.tools.metric_monitor.api import match_diagnose_knowledge

    if phase == "ada":
        from server.utils import load_local_embeddings
        import tiktoken

        corpus = json.loads((output / "corpus.json").read_text())
        write_json(output / "public-input-proof.json", verify_public_inputs(corpus))
        provider = load_local_embeddings(model=ADA)
        destination = str(provider.client._client.base_url).rstrip("/")
        if destination != "https://api.openai.com/v1":
            raise RuntimeError("This control only permits the official OpenAI API endpoint.")
        encoding = tiktoken.encoding_for_model(ADA)
        public_texts = [text for item in corpus.values() for text in item["documents"]]
        allowed_inputs = {tuple(encoding.encode(text, allowed_special=provider.allowed_special,
                                               disallowed_special=provider.disallowed_special))
                          for text in public_texts + list(ALLOWED_QUERIES)}
        resource = provider.client._client.with_options(timeout=45, max_retries=0).embeddings
        adapter = AuditedEmbeddingAPI(
            resource,
            ROOT / ".runtime/retrieval-model-comparison" / output.name / "embedding-cache.json",
            output / "embedding-api-calls.json", allowed_inputs)
        provider.client = adapter

    services = {name: KBServiceFactory.get_service(name, "chromadb") for name in EXPERTS}
    corpus_path = output / "corpus.json"
    if phase == "mpnet":
        corpus = {name: services[name].chroma.get(include=["documents", "metadatas", "embeddings"])
                  for name in EXPERTS}
        source_fingerprints = {name: digest(corpus_rows(snapshot, True))
                               for name, snapshot in corpus.items()}
        write_json(output / "mpnet-index-fingerprints.json", source_fingerprints)
        write_json(corpus_path, {name: {key: snapshot[key] for key in
                                      ("ids", "documents", "metadatas")}
                                 for name, snapshot in corpus.items()})
        write_json(output / "public-input-proof.json", verify_public_inputs(corpus))
    else:
        corpus = json.loads(corpus_path.read_text(encoding="utf-8"))
        for name, service in services.items():
            if service.chroma._collection.count() == 0:
                service.chroma.add_texts(corpus[name]["documents"],
                                        metadatas=corpus[name]["metadatas"], ids=corpus[name]["ids"])
            actual = service.chroma.get(include=["documents", "metadatas"])
            assert corpus_rows(actual) == corpus_rows(corpus[name])

    case = json.loads(INPUT.read_text(encoding="utf-8"))
    Path(configs.DIAGNOSTIC_RESULTS_PATH, current_diag_time).mkdir(parents=True, exist_ok=True)
    original_search = anomaly_analysis.search_docs
    captures = []

    def capture(query, knowledge_base_name, top_k, score_threshold):
        assert top_k == 2 and score_threshold == 0.4
        assert query in ALLOWED_QUERIES
        service = services[knowledge_base_name]
        raw = service.chroma.similarity_search_with_score(query, k=top_k * 2)
        result = original_search(query, knowledge_base_name, top_k, score_threshold)
        captures.append({
            "expert": knowledge_base_name, "query": query, "top_k": top_k,
            "threshold": score_threshold,
            "raw_candidates": [{"cause_name": doc.metadata.get("cause_name"),
                                "distance": float(score), "page_content": doc.page_content}
                               for doc, score in raw],
            "hits": [{"cause_name": doc.metadata.get("cause_name"), "distance": doc.score}
                     for doc in result],
        })
        return result

    anomaly_analysis.search_docs = capture
    try:
        for expert in EXPERTS:
            match_diagnose_knowledge(case["start_time"], case["end_time"],
                                    metric_name=expert, alert_metric="node:ins:cpu_usage",
                                    diag_id="embedding-control", enable_prometheus=False)
    finally:
        anomaly_analysis.search_docs = original_search
    assert len(captures) == 4

    controls = {}
    for name, service in services.items():
        stored = service.chroma.get(include=["documents", "metadatas", "embeddings"])
        assert corpus_rows(stored) == corpus_rows(corpus[name])
        vectors = np.asarray(stored["embeddings"])
        vector = service.chroma._embedding_function.embed_query(stored["documents"][0])
        self_neighbor = service.chroma._collection.query(
            query_embeddings=[vector], n_results=1, include=["distances"])
        first_query = next(row["query"] for row in captures if row["expert"] == name)
        query_vector = np.asarray(service.chroma._embedding_function.embed_query(first_query))
        neighbors = service.chroma._collection.query(
            query_embeddings=[query_vector.tolist()], n_results=1, include=["embeddings", "distances"])
        computed = float(np.sum((query_vector - neighbors["embeddings"][0][0]) ** 2))
        self_distance = float(self_neighbor["distances"][0][0])
        assert self_distance < 1e-4
        assert abs(computed - neighbors["distances"][0][0]) < 1e-4
        assert np.max(np.abs(np.linalg.norm(vectors, axis=1) - 1)) < 1e-4
        controls[name] = {"chunks": len(vectors), "dimension": vectors.shape[1],
                          "corpus_sha256": digest(corpus_rows(stored)),
                          "self_query_distance": self_distance,
                          "native_nearest_distance": float(neighbors["distances"][0][0]),
                          "computed_squared_l2": computed,
                          "collection_metadata": service.chroma._collection.metadata}

    import chromadb
    source_client = chromadb.PersistentClient(path=original_store)
    expected = json.loads((output / "mpnet-index-fingerprints.json").read_text())
    for name in EXPERTS:
        source = source_client.get_collection(name).get(include=["documents", "metadatas", "embeddings"])
        assert digest(corpus_rows(source, True)) == expected[name]

    report = {"phase": phase, "embedding_model": configs.EMBEDDING_MODEL,
              "calls": captures, "controls": controls,
              "source_mpnet_index_unchanged": True,
              "embedding_api_requests": len(adapter.calls) if adapter else 0,
              "embedding_api_cache_hits": adapter.cache_hits if adapter else 0,
              "embedding_api_tokens": sum(call.get("usage", {}).get("total_tokens", 0)
                                          for call in adapter.calls) if adapter else 0,
              "chat_completion_calls": 0}
    write_json(output / f"{phase}.json", report)
    print(json.dumps({"phase": phase, "hit_counts": [len(row["hits"]) for row in captures],
                      "nearest_distances": [row["raw_candidates"][0]["distance"] for row in captures]}),
          file=sys.__stdout__, flush=True)


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--phase", choices=("mpnet", "ada"))
    parser.add_argument("--output", type=Path)
    options = parser.parse_args()
    if options.phase:
        options.output.mkdir(parents=True, exist_ok=True)
        with (options.output / f"{options.phase}.log").open("w", encoding="utf-8") as log:
            with contextlib.redirect_stdout(log):
                run_phase(options.phase, options.output)
        return

    identifier = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")
    output = options.output or CASE2_ANALYSIS / "retrieval-model-comparison" / identifier
    output.mkdir(parents=True, exist_ok=True)
    before = guarded_hashes()
    environment = os.environ.copy()
    environment.update(HF_HUB_OFFLINE="1", TRANSFORMERS_OFFLINE="1")
    phases = ("ada",) if (output / "mpnet.json").exists() else ("mpnet", "ada")
    for phase in phases:
        environment["OPENAI_API_KEY"] = ""
        command = [sys.executable, str(Path(__file__).resolve()), "--phase", phase, "--output", str(output)]
        try:
            subprocess.run(command, cwd=RUNTIME, env=environment, check=True, timeout=240)
        except (subprocess.CalledProcessError, subprocess.TimeoutExpired) as error:
            write_json(output / "status.json", {"ok": False, "phase": phase,
                                               "error_type": type(error).__name__,
                                               "guarded_files_unchanged": before == guarded_hashes()})
            raise
    assert before == guarded_hashes()
    mpnet = json.loads((output / "mpnet.json").read_text())
    ada = json.loads((output / "ada.json").read_text())
    rows = []
    for left, right in zip(mpnet["calls"], ada["calls"]):
        assert (left["expert"], left["query"], left["top_k"], left["threshold"]) == (
            right["expert"], right["query"], right["top_k"], right["threshold"])
        rows.append({"expert": left["expert"], "query": left["query"], "threshold": 0.4,
                     "mpnet_nearest_distance": left["raw_candidates"][0]["distance"],
                     "ada_nearest_distance": right["raw_candidates"][0]["distance"],
                     "mpnet_hits": left["hits"], "ada_hits": right["hits"]})
    for name in EXPERTS:
        assert mpnet["controls"][name]["corpus_sha256"] == ada["controls"][name]["corpus_sha256"]
    report = {"ok": True, "run_id": output.name, "comparison": rows,
              "same_corpus_and_queries": True, "guarded_files_unchanged": True,
              "guarded_file_sha256": before, "source_mpnet_index_unchanged": True,
              "embedding_api_requests": ada["embedding_api_requests"],
              "embedding_api_tokens": ada["embedding_api_tokens"],
              "chat_completion_calls": 0,
              "preflight": json.loads((CASE2_PREPARE / "ada-embedding-preflight.json").read_text())}
    write_json(output / "comparison.json", report)
    write_json(CASE2_ANALYSIS / "latest-retrieval-model-comparison.json", {
        "ok": True, "run_id": output.name, "report_path": str((output / "comparison.json").relative_to(ROOT))})
    print(json.dumps({"report": str(output / "comparison.json"),
                      "embedding_requests": ada["embedding_api_requests"],
                      "embedding_tokens": ada["embedding_api_tokens"],
                      "chat_completion_calls": 0}, indent=2))


if __name__ == "__main__":
    try:
        main()
    except Exception as error:
        # API exception bodies can contain sensitive request details; report only the type.
        print(json.dumps({"ok": False, "error_type": type(error).__name__,
                          "http_status": getattr(error, "status_code", None)}), file=sys.stderr)
        raise SystemExit(1)
