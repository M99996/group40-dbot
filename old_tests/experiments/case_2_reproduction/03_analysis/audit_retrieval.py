"""Reproduce native retrieval and inspect filtering without changing its settings."""

import contextlib
import hashlib
import io
import json
import os
import sys
from datetime import datetime, timezone
from pathlib import Path

import numpy as np
if not __package__:
    sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

from result_paths import CASE2_ANALYSIS, ROOT, case2_run_directory

RUNTIME = ROOT / ".runtime/DB-GPT"
INPUT = case2_run_directory("20261105T201559128404Z") / "input.json"


def fingerprint(collection):
    snapshot = collection.get(include=["documents", "metadatas", "embeddings"])
    rows = sorted(zip(snapshot["ids"], snapshot["documents"],
                      snapshot["metadatas"], snapshot["embeddings"]))
    return hashlib.sha256(json.dumps(rows, sort_keys=True).encode()).hexdigest()


def summarize(candidates):
    return [{"cause_name": doc.metadata.get("cause_name"), "distance": float(score),
             "page_content": doc.page_content} for doc, score in candidates]


def main():
    if os.environ.get("OPENAI_API_KEY"):
        raise RuntimeError("Run this audit without an API key.")
    os.chdir(RUNTIME)
    sys.path.insert(0, str(RUNTIME))
    sys.argv = ["audit_retrieval.py", "--anomaly_file", str(INPUT),
                "--config_file", "config_reproduction.yaml"]
    case = json.loads(INPUT.read_text(encoding="utf-8"))
    # This audit preserves the historical MPNet baseline after Ada is restored.
    import configs
    configs.EMBEDDING_MODEL = "all-mpnet-base-v2"
    configs.MODEL_PATH["embed_model"][configs.EMBEDDING_MODEL] = os.environ.get(
        "DBOT_SENTENCE_MODEL", "sentence-transformers/all-mpnet-base-v2")
    configs.kbs_config["chromadb"]["persist_directory"] = str(RUNTIME / "chroma_db")
    from configs import DIAGNOSTIC_RESULTS_PATH, EMBEDDING_MODEL
    from multiagents.tools.metrics import current_diag_time
    from multiagents.tools.metric_monitor import anomaly_analysis
    from multiagents.tools.metric_monitor.api import match_diagnose_knowledge
    from server.knowledge_base.kb_doc_api import fetch_expert_kb_names
    from server.knowledge_base.kb_service.base import KBServiceFactory

    Path(DIAGNOSTIC_RESULTS_PATH, current_diag_time).mkdir(parents=True, exist_ok=True)
    services = {name: KBServiceFactory.get_service(name, "chromadb")
                for name in fetch_expert_kb_names()}
    counts = {name: service.chroma._collection.count() for name, service in services.items()}
    before = {name: fingerprint(services[name].chroma._collection)
              for name in ("CpuExpert", "QueryExpert")}
    config_paths = [RUNTIME / "configs" / name for name in
                    ("model_config.py", "kb_config.py", "diagnose_config.py")]
    config_before = {str(path): hashlib.sha256(path.read_bytes()).hexdigest()
                     for path in config_paths}
    captures = []
    original_search = anomaly_analysis.search_docs

    def capture(query, knowledge_base_name, top_k, score_threshold):
        service = services[knowledge_base_name]
        raw = service.chroma.similarity_search_with_score(query, k=top_k * 2)
        result = original_search(query, knowledge_base_name, top_k, score_threshold)
        variants = {}
        for threshold in (0.4, 0.8, None):
            docs = original_search(query, knowledge_base_name, top_k, threshold)
            variants[str(threshold)] = [{"cause_name": doc.metadata.get("cause_name"),
                                        "distance": doc.score} for doc in docs]
        captures.append({"expert": knowledge_base_name, "query": query,
                         "threshold": score_threshold, "native_hits": len(result),
                         "raw_top_four": summarize(raw), "threshold_probe": variants})
        return result

    log = io.StringIO()
    with contextlib.redirect_stdout(log):
        anomaly_analysis.search_docs = capture
        try:
            for expert in ("CpuExpert", "QueryExpert"):
                match_diagnose_knowledge(case["start_time"], case["end_time"],
                                        metric_name=expert, alert_metric="node:ins:cpu_usage",
                                        diag_id="retrieval-audit", enable_prometheus=False)
        finally:
            anomaly_analysis.search_docs = original_search

    controls = {}
    workload_probes = {}
    for expert in ("CpuExpert", "QueryExpert"):
        service = services[expert]
        collection = service.chroma._collection
        snapshot = collection.get(include=["documents", "metadatas", "embeddings"])
        stored = np.asarray(snapshot["embeddings"][0])
        reembedded = np.asarray(service.chroma._embedding_function.embed_query(snapshot["documents"][0]))
        query = next(row["query"] for row in captures if row["expert"] == expert)
        query_vector = service.chroma._embedding_function.embed_query(query)
        neighbor = collection.query(query_embeddings=[query_vector], n_results=1,
                                    include=["embeddings", "distances"])
        computed = float(np.sum((np.asarray(query_vector) - neighbor["embeddings"][0][0]) ** 2))
        self_distance = float(service.chroma.similarity_search_with_score(snapshot["documents"][0], k=1)[0][1])
        controls[expert] = {
            "dimension": int(stored.size), "stored_norm": float(np.linalg.norm(stored)),
            "stored_reembedded_max_error": float(np.max(np.abs(stored - reembedded))),
            "self_query_distance": self_distance, "native_distance": float(neighbor["distances"][0][0]),
            "computed_squared_l2": computed,
            "metric_literal_document_counts": {
                name: sum(name in text for text in snapshot["documents"])
                for name in case["exceptions"]["cpu"]},
            "description_metadata_count": sum(bool(meta.get("desc")) for meta in snapshot["metadatas"]),
        }
        workload_query = case["workload"]
        if not isinstance(workload_query, str):
            workload_query = json.dumps(workload_query, ensure_ascii=False)
        workload_probes[expert] = {
            "query": workload_query,
            "raw_top_four": summarize(service.chroma.similarity_search_with_score(workload_query, k=4)),
        }
        assert controls[expert]["stored_reembedded_max_error"] < 1e-4
        assert self_distance < 1e-4
        assert abs(computed - controls[expert]["native_distance"]) < 1e-4
        assert fingerprint(collection) == before[expert]

    assert len(captures) == 4
    assert all(row["native_hits"] == 0 and row["raw_top_four"][0]["distance"] > 0.4
               for row in captures)
    assert all(hashlib.sha256(path.read_bytes()).hexdigest() == config_before[str(path)]
               for path in config_paths)
    output = CASE2_ANALYSIS / "retrieval-audit-current.json"
    report = {"checked_at_utc": datetime.now(timezone.utc).isoformat(),
              "embedding_model": EMBEDDING_MODEL, "collection_counts": counts,
              "native_calls": captures, "embedding_controls": controls,
              "actual_workload_query_probes": workload_probes, "llm_calls": 0,
              "config_unchanged": True, "audited_collections_unchanged": True,
              "production_retrieval_modified": False}
    output.write_text(json.dumps(report, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    (CASE2_ANALYSIS / "retrieval-audit-current.log").write_text(log.getvalue(), encoding="utf-8")
    print(json.dumps({"output": str(output), "chunks": sum(counts.values()),
                      "native_hits": [row["native_hits"] for row in captures],
                      "nearest_distances": [row["raw_top_four"][0]["distance"] for row in captures],
                      "llm_calls": 0}, indent=2))


if __name__ == "__main__":
    main()
