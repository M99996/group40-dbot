"""Record retrieval observations and run the original complete diagnosis entry point."""

import json
import os
import runpy
import sys
import time
from pathlib import Path

sys.path[:0] = [str(Path.cwd()), str(Path(__file__).resolve().parents[1])]
from knowledge_index.ada_runtime import install_audit

output = Path(os.environ["DBOT_API_LOG"]).parent
audited = install_audit(output / "embedding_api_calls.json")
from multiagents.tools.metric_monitor import anomaly_analysis

native_search = anomaly_analysis.search_docs


def recorded_search(query, knowledge_base_name, top_k, score_threshold):
    started = time.monotonic()
    results = native_search(query, knowledge_base_name, top_k, score_threshold)
    record = {"query": query, "expert": knowledge_base_name, "top_k": top_k,
              "threshold": score_threshold, "seconds": round(time.monotonic() - started, 3),
              "results": [{"cause_name": item.metadata.get("cause_name"), "distance": item.score}
                          for item in results]}
    with (output / "retrieval_calls.jsonl").open("a", encoding="utf-8") as stream:
        stream.write(json.dumps(record, ensure_ascii=False) + "\n")
    return results


anomaly_analysis.search_docs = recorded_search
try:
    runpy.run_path(str(Path.cwd() / "run_diagnose.py"), run_name="__main__")
finally:
    anomaly_analysis.search_docs = native_search
    if audited:
        (output / "embedding_cache_status.json").write_text(json.dumps({
            "cache_hits": audited.cache_hits, "api_calls": len(audited.calls),
            "api_tokens": sum(call["usage"]["total_tokens"] for call in audited.calls)}, indent=2) + "\n")
