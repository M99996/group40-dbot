"""Compare the completed Ada diagnosis with the preserved first MPNet diagnosis."""

import argparse
import ast
import json
import re
import sys
from pathlib import Path

if not __package__:
    sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

from run_case import root_cause_text
from environment_checks.preflight import ROOT, write_json
from result_paths import CASE2_ADA_STATUS, CASE2_ANALYSIS, case2_run_directory


def read_run(run_id):
    folder = case2_run_directory(run_id)
    manifest = json.loads((folder / "manifest.json").read_text(encoding="utf-8"))
    record = json.loads((folder / "diagnosis.json").read_text(encoding="utf-8"))
    calls = [json.loads(line) for line in (folder / "api_calls.jsonl").read_text(encoding="utf-8").splitlines()
             if line.strip()]
    labels = [row["response"] for row in calls if row.get("task") == "label"]
    console = (folder / "console.log").read_text(encoding="utf-8")
    retrieval_file = folder / "retrieval_calls.jsonl"
    retrieval = ([json.loads(line) for line in retrieval_file.read_text(encoding="utf-8").splitlines() if line.strip()]
                 if retrieval_file.exists() else [])
    hits = ([len(row["results"]) for row in retrieval] if retrieval
            else [int(value) for value in re.findall(r"知识库采用其中的(\d+)条相关文档", console)])
    duration = re.search(r"During Time : ([\d.]+)", console)
    citations = record["report"].partition("## Citations")[2].partition("## Diagnosis Process")[0]
    return {
        "manifest": manifest, "input": json.loads((folder / "input.json").read_text(encoding="utf-8")),
        "summary": {"run_id": run_id, "model": manifest["model"],
                    "reasoning_effort": manifest.get("reasoning_effort"),
                    "experts": [name for name in record.get("anomalyAnalysis", {})
                                if name not in ("RoleAssigner", "Solver")],
                    "label_response": labels[-1] if labels else None,
                    "retrieval_hit_counts": hits, "retrieval_results_total": sum(hits),
                    "retrieval_calls": retrieval,
                    "knowledge_citation_count": len(re.findall(r"<summary>.*?\[\d+\]", citations)),
                    "root_cause": root_cause_text(record["report"]),
                    "api_calls": len(calls),
                    "total_tokens": sum((row.get("usage") or {}).get("total_tokens", 0) for row in calls),
                    "native_diagnosis_seconds": float(duration[1]) if duration else None,
                    "report_path": str((folder / "diagnosis.md").relative_to(ROOT))},
    }


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--baseline", default="20261105T201559128404Z")
    options = parser.parse_args()
    latest = json.loads(CASE2_ADA_STATUS.read_text(encoding="utf-8"))
    assert latest["status"] == "completed" and latest["live_diagnosis_complete"]
    old, new = read_run(options.baseline), read_run(latest["run_id"])
    assert old["input"] == new["input"]
    assert old["manifest"]["model"] == new["manifest"]["model"]
    assert old["manifest"].get("reasoning_effort") == new["manifest"].get("reasoning_effort")
    assert all(row["threshold"] == 0.4 and row["top_k"] == 2
               for row in new["summary"]["retrieval_calls"])
    report = {"same_sanitized_input": True, "same_chat_model_and_reasoning": True,
              "threshold": 0.4, "retrieval_logic_changed": False,
              "baseline": old["summary"], "ada": new["summary"],
              "same_label_response": old["summary"]["label_response"] == new["summary"]["label_response"],
              "comparison_limitations": [
                  "CPU missing-data handling was repaired after the first MPNet diagnosis.",
                  "One complete run per model does not establish general diagnostic accuracy or a causal quality gain.",
                  "The earlier controlled retrieval comparison isolated the embedding model on identical queries.",
              ]}
    expected_labels = old["manifest"].get("ground_truth_labels", [])
    report["sample_labels"] = expected_labels
    for name in ("baseline", "ada"):
        labels = ast.literal_eval(report[name]["label_response"])
        report[name]["strict_sample_label_match"] = set(labels) == set(expected_labels)
    write_json(CASE2_ANALYSIS / "ada-diagnosis-comparison.json", report)
    print(json.dumps({"same_input": True, "baseline_label": old["summary"]["label_response"],
                      "ada_label": new["summary"]["label_response"],
                      "baseline_retrieval_hits": old["summary"]["retrieval_hit_counts"],
                      "ada_retrieval_hits": new["summary"]["retrieval_hit_counts"],
                      "baseline_api_calls": old["summary"]["api_calls"],
                      "ada_api_calls": new["summary"]["api_calls"],
                      "ada_tokens": new["summary"]["total_tokens"]}, indent=2))


if __name__ == "__main__":
    main()
