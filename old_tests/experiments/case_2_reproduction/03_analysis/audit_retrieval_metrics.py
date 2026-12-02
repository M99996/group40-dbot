"""Audit a recorded case using native tools, cached embeddings, and no network."""

import argparse
import hashlib
import json
import os
import re
import sys
from pathlib import Path

import numpy as np
if not __package__:
    sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

from result_paths import CASE2_ANALYSIS, ROOT, case2_run_directory

SOURCE = ROOT / "third_party/DB-GPT"


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--run-id", default="20261105T201559128404Z")
    parser.add_argument("--runtime", type=Path, default=ROOT / ".runtime/DB-GPT")
    options = parser.parse_args()
    run_dir = case2_run_directory(options.run_id)
    input_path = run_dir / "input.json"
    source_path = SOURCE / "test_cases/testing_cases_2.json"
    source_case = json.loads(source_path.read_text(encoding="utf-8"))
    replay_case = json.loads(input_path.read_text(encoding="utf-8"))
    if source_case["exceptions"] != replay_case["exceptions"]:
        raise RuntimeError("The saved metrics differ from the original example.")
    config_paths = [options.runtime / relative for relative in [
        "configs/model_config.py", "configs/kb_config.py",
        "configs/diagnose_config.py", "multiagents/agent_conf/config_reproduction.yaml"]]
    config_hashes = {str(path.relative_to(options.runtime)): hashlib.sha256(path.read_bytes()).hexdigest()
                     for path in config_paths}

    # The native metric module reads command-line arguments during import.
    os.chdir(options.runtime)
    sys.path.insert(0, str(options.runtime))
    sys.argv = ["audit_retrieval_metrics.py", "--anomaly_file", str(input_path),
                "--config_file", "config_reproduction.yaml"]
    # Preserve the historical MPNet baseline without changing generated files.
    import configs
    configs.EMBEDDING_MODEL = "all-mpnet-base-v2"
    configs.MODEL_PATH["embed_model"][configs.EMBEDDING_MODEL] = os.environ.get(
        "DBOT_SENTENCE_MODEL", "sentence-transformers/all-mpnet-base-v2")
    configs.kbs_config["chromadb"]["persist_directory"] = str(options.runtime / "chroma_db")
    from configs import DIAGNOSTIC_RESULTS_PATH, EMBEDDING_MODEL
    from multiagents.tools.metrics import anomaly, current_diag_time, obtain_values_of_metrics
    from multiagents.tools.metric_monitor import anomaly_analysis
    from multiagents.tools.metric_monitor.api import match_diagnose_knowledge, whether_is_abnormal_metric
    from prometheus_service_docker.prometheus_abnormal_metric import prometheus_metrics
    from server.knowledge_base.kb_doc_api import fetch_expert_kb_names
    from server.knowledge_base.kb_service.base import KBServiceFactory

    Path(DIAGNOSTIC_RESULTS_PATH, current_diag_time).mkdir(parents=True, exist_ok=True)
    flat_metrics = anomaly["exceptions"]
    cpu_query = prometheus_metrics["cpu_usage"]
    cpu_lookup_key = cpu_query.split("{")[0]
    alert_instances = []
    for group in replay_case["alerts"]:
        for event in group.get("alerts", []):
            alert_instances.append({
                "labels": event.get("labels", {}),
                "annotations": event.get("annotations", {}),
            })
    scalar_group_queries = [query.split("{")[0] for query in prometheus_metrics["cpu_metrics"]]
    metric_audit = {
        "source_sha256": hashlib.sha256(source_path.read_bytes()).hexdigest(),
        "replay_sha256": hashlib.sha256(input_path.read_bytes()).hexdigest(),
        "source_and_replay_metrics_identical": True,
        "recorded_metric_keys": sorted(flat_metrics),
        "recorded_cpu_metric_keys": sorted(replay_case["exceptions"]["cpu"]),
        "cpu_usage_promql": cpu_query,
        "cpu_usage_lookup_key": cpu_lookup_key,
        "cpu_usage_in_exported_cpu_group": cpu_query in prometheus_metrics["cpu_metrics"],
        "cpu_usage_lookup_present": cpu_lookup_key in flat_metrics,
        "raw_cpu_counter_present": any("node_cpu_seconds_total" in key for key in flat_metrics),
        "alert_recording_rule_present": any("node:ins:cpu_usage" in key for key in flat_metrics),
        "exported_cpu_group_lookup_keys": scalar_group_queries,
        "cpu_usage_tool_result": whether_is_abnormal_metric(
            0, 0, metric_name="cpu_usage", diag_id="audit", enable_prometheus=False),
        "raw_metric_tool_result": whether_is_abnormal_metric(
            0, 0, metric_name="node_procs_running", diag_id="audit", enable_prometheus=False),
        "lookup_returns_empty": obtain_values_of_metrics("audit", [cpu_query], 0, 0) == {},
        "alerts": alert_instances,
    }

    experts = fetch_expert_kb_names()
    counts = {name: KBServiceFactory.get_service(name, "chromadb").chroma._collection.count()
              for name in experts}
    captures = []
    original_search = anomaly_analysis.search_docs
    controls = {}

    def capture_search(query, knowledge_base_name, top_k, score_threshold):
        service = KBServiceFactory.get_service(knowledge_base_name, "chromadb")
        count = service.chroma._collection.count()
        candidates = service.chroma.similarity_search_with_score(query, k=count)
        original_results = original_search(
            query, knowledge_base_name=knowledge_base_name,
            top_k=top_k, score_threshold=score_threshold)
        texts = service.chroma.get(include=["documents"])["documents"]
        observed_names = list(replay_case["exceptions"]["cpu"])
        capture = {
            "expert": knowledge_base_name, "query": query,
            "native_threshold": score_threshold, "native_results": len(original_results),
            "raw_candidate_count": len(candidates),
            "raw_min_distance": float(candidates[0][1]),
            "raw_max_distance": float(candidates[-1][1]),
            "distance_threshold_counts_before_deduplication": {
                str(threshold): sum(float(score) <= threshold for _, score in candidates[:top_k * 2])
                for threshold in [0.4, 0.6, 0.8, 1.0, 1.2, 1.5, 2.0]},
            "observed_metric_literal_document_counts": {
                name: sum(name in text for text in texts) for name in observed_names},
            "top_candidates": [{
                "cause_name": doc.metadata.get("cause_name"), "distance": float(distance),
                "page_content": doc.page_content, "description": doc.metadata.get("desc", "")
            } for doc, distance in candidates[:5]],
        }
        captures.append(capture)
        if knowledge_base_name not in controls:
            collection = service.chroma._collection
            first = collection.get(limit=1, include=["documents", "metadatas", "embeddings"])
            stored = np.asarray(first["embeddings"][0])
            embedded = np.asarray(service.chroma._embedding_function.embed_query(first["documents"][0]))
            query_vector = service.chroma._embedding_function.embed_query(query)
            neighbors = collection.query(
                query_embeddings=[query_vector], n_results=1,
                include=["embeddings", "distances", "metadatas"])
            neighbor = np.asarray(neighbors["embeddings"][0][0])
            q = np.asarray(query_vector)
            native_distance = float(neighbors["distances"][0][0])
            squared_l2 = float(np.sum((q - neighbor) ** 2))
            document_results = service.chroma.similarity_search_with_score(first["documents"][0], k=1)
            controls[knowledge_base_name] = {
                "collection_metadata": collection.metadata,
                "embedding_model": EMBEDDING_MODEL, "dimension": int(stored.size),
                "stored_vector_norm": float(np.linalg.norm(stored)),
                "reembedded_vector_norm": float(np.linalg.norm(embedded)),
                "stored_vs_reembedded_max_difference": float(np.max(np.abs(stored - embedded))),
                "indexed_document_self_distance": float(document_results[0][1]),
                "raw_native_distance": native_distance,
                "computed_squared_l2": squared_l2,
                "cosine_similarity_to_best_candidate": float(np.dot(q, neighbor) /
                    (np.linalg.norm(q) * np.linalg.norm(neighbor))),
            }
        return original_results

    anomaly_analysis.search_docs = capture_search
    tool_results = {}
    try:
        for expert in ["CpuExpert", "QueryExpert"]:
            text, charts, knowledge = match_diagnose_knowledge(
                replay_case["start_time"], replay_case["end_time"], metric_name=expert,
                alert_metric="node:ins:cpu_usage{instance=\"172.27.58.65:9100\"}",
                diag_id="audit", enable_prometheus=False)
            tool_results[expert] = {"knowledge_items": len(knowledge),
                                    "chart_series": len(charts),
                                    "workload_preserved_in_observation": "delete from table1" in text.lower()}
    finally:
        anomaly_analysis.search_docs = original_search

    historical_log = (run_dir / "console.log").read_text(encoding="utf-8")
    historical_counts = [int(x) for x in re.findall(r"知识库采用其中的(\d+)条相关文档", historical_log)]
    assert len(captures) == 4
    assert [row["native_results"] for row in captures] == historical_counts == [0, 0, 0, 0]
    assert all(row["raw_candidate_count"] > 0 and row["raw_min_distance"] > 0.4 for row in captures)
    assert all(row["stored_vs_reembedded_max_difference"] < 0.0001 for row in controls.values())
    assert all(abs(row["raw_native_distance"] - row["computed_squared_l2"]) < 0.0001
               for row in controls.values())
    for path in config_paths:
        assert hashlib.sha256(path.read_bytes()).hexdigest() == config_hashes[str(path.relative_to(options.runtime))]
    assert counts == {name: KBServiceFactory.get_service(name, "chromadb").chroma._collection.count()
                      for name in experts}
    assert metric_audit["lookup_returns_empty"] and not metric_audit["raw_cpu_counter_present"]
    report = {
        "run_id": options.run_id, "llm_calls": 0,
        "network_policy": "Run with docker --network none and offline model cache flags.",
        "metrics": metric_audit, "collection_counts": counts,
        "historical_retrieval_hit_counts": historical_counts,
        "retrieval_calls": captures, "embedding_controls": controls,
        "native_tool_results": tool_results,
        "unchanged_runtime_config_sha256": config_hashes,
        "production_configuration_modified": False,
    }
    output = CASE2_ANALYSIS / "retrieval-metrics-audit.json"
    output.write_text(json.dumps(report, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    print(json.dumps({
        "output": str(output), "metric_lookup_missing": metric_audit["lookup_returns_empty"],
        "collection_chunks": sum(counts.values()), "native_hit_counts": historical_counts,
        "raw_min_distances": [round(row["raw_min_distance"], 6) for row in captures],
        "stored_embedding_errors": {name: value["stored_vs_reembedded_max_difference"]
                                    for name, value in controls.items()},
        "llm_calls": 0,
    }, indent=2))


if __name__ == "__main__":
    main()
