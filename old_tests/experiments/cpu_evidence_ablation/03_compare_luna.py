"""Collect an auditable comparison of the four saved Luna diagnoses."""

import argparse
from collections import Counter
import hashlib
import json
from pathlib import Path
import re
import runpy
import sys

runner = runpy.run_path(str(Path(__file__).with_name("02_run_luna.py")))
flow = runner["flow"]
sys.path.insert(0, str(Path(flow.__file__).parent / "action_retry_retest"))
from action_metrics import RETRY_LOG, action_trace
from analysis_report import load_jsonl
from evaluate_offline import score_prediction


def single_response(calls, task):
    matches = [{"line": index, "response": row["response"]}
               for index, row in enumerate(calls, 1) if row["task"] == task]
    if len(matches) != 1:
        raise ValueError(f"Expected one {task} response, found {len(matches)}.")
    return matches[0]


def observed_cpu(calls):
    observations = []
    for index, row in enumerate(calls, 1):
        for message in row["messages"]:
            for line in (message.get("content") or "").splitlines():
                if not line.strip().startswith('Observation: {"metric": "cpu_usage"'):
                    continue
                value = json.loads(line.strip().removeprefix("Observation: "))
                if all(item["value"] != value for item in observations):
                    observations.append({"first_seen_at_request": index, "role": row["role"], "value": value})
    return observations


def observed_load_and_processes(calls):
    pattern = re.compile(r"(node_load1|node_procs_running|node_procs_blocked)"
                         r" contains abnormal patterns: the max value is ([\d.]+?)\s*,")
    peaks = {}
    for index, row in enumerate(calls, 1):
        for message in row["messages"]:
            for line in (message.get("content") or "").splitlines():
                if line.strip().startswith("Observation: "):
                    for metric, maximum in pattern.findall(line):
                        peaks.setdefault(metric, {"maximum": float(maximum), "first_seen_at_request": index})
    return peaks


def summarize(run, status_path, status, condition, protocol):
    calls = load_jsonl(run / "api_calls.jsonl")
    if len(calls) != status["api_calls"]:
        raise ValueError("The API log count differs from the run status.")
    console = (run / "console.log").read_text(encoding="utf-8", errors="replace")
    searches = load_jsonl(run / "retrieval_calls.jsonl")
    if any(search["threshold"] != protocol["fixed_runtime"]["tool_distance_threshold"] for search in searches):
        raise ValueError("A retrieval used a different threshold from the protocol.")
    root = single_response(calls, "refine_root_cause")
    label = single_response(calls, "label")
    saved_report = flow.recorded_root_cause(flow.read_json(run / "diagnosis.json")["report"])
    if not saved_report:
        raise ValueError("The run is missing the saved root-cause report.")
    scored = score_prediction({"case_id": condition["case_id"], "status": "completed",
                               "root_cause": saved_report, "labels": label["response"]},
                              condition["reference_labels"], protocol["label_vocabulary"])
    (alert_request,) = [row for row in calls if row["task"] == "desc"]
    alert_lines = [line.strip().removeprefix("Alert Description:").strip()
                   for message in alert_request["messages"] for line in (message.get("content") or "").splitlines()
                   if line.strip().startswith("Alert Description:")]
    dispatches = Counter(re.findall(r"^  Name: ([A-Za-z_]\w*)[ \t]*\r?\n  Parameters:", console, re.M))
    trace = action_trace(calls, verify_repair=True)
    initial_request = hashlib.sha256(json.dumps(
        alert_request["messages"], ensure_ascii=False, sort_keys=True).encode("utf-8")).hexdigest()
    artifacts = {file.relative_to(flow.ROOT).as_posix(): flow.digest(file)
                 for file in (status_path, *(run / name for name in
                                             ("input.json", "api_calls.jsonl", "retrieval_calls.jsonl",
                                              "console.log", "diagnosis.json", "diagnosis.md"))) if file.is_file()}
    return {
        "case_id": condition["case_id"], "arm": condition["arm"], "run_id": status["run_id"],
        "input_sha256": status["input_sha256"], "raw_directory": status["artifacts_directory"],
        "alert_descriptions_in_request": alert_lines, "initial_alert_request_sha256": initial_request,
        "role_assignment": single_response(calls, "assign_role"),
        "cpu_tool_observations_in_requests": observed_cpu(calls),
        "load_and_process_metrics_in_requests": observed_load_and_processes(calls),
        "tool_dispatches": dict(dispatches), "actions": trace["action_count"],
        "logged_parse_retries": len(RETRY_LOG.findall(console)), "action_check_issues": trace["issues"],
        "retrieval_queries": len(searches), "retrievals_with_hits": sum(bool(row["results"]) for row in searches),
        "retrieved_knowledge": sorted({item["cause_name"] for row in searches for item in row["results"]}),
        "expert_root_cause_responses": [{"line": index, "role": row["role"], "response": row["response"]}
                                        for index, row in enumerate(calls, 1) if row["task"] == "expert_root_cause"],
        "refined_root_cause": root, "final_label_response": label, "score": scored,
        "diagnosis_requests": len(calls), "diagnosis_tokens": status["total_tokens"],
        "embedding_requests": status.get("embedding_api_calls"), "elapsed_seconds": status["elapsed_seconds"],
        "artifact_sha256": artifacts,
    }


def compare(name):
    batch = runner["batch_directory"](name)
    path = batch / "protocol.json"
    protocol = flow.read_json(path)
    results = {}
    for arm in protocol["run_order"]:
        condition = protocol["conditions"][arm]
        saved = runner["completed_status"](batch / arm, condition, protocol)
        if not saved:
            raise RuntimeError("A completed diagnosis is missing for " + arm)
        status_path, status, run = saved
        results[arm] = summarize(run, status_path, status, condition, protocol)
    pairs = {}
    for number in (2, 5):
        a, b = (results[f"case-{number}-{arm}"] for arm in ("a", "b"))
        a_labels, b_labels = (set(row["score"]["scored_labels"]) for row in (a, b))
        pairs[str(number)] = {"identical_input": a["input_sha256"] == b["input_sha256"],
                              "identical_initial_alert_request": (a["initial_alert_request_sha256"]
                                                                  == b["initial_alert_request_sha256"]),
                              "labels_added_in_b": sorted(b_labels - a_labels),
                              "labels_removed_in_b": sorted(a_labels - b_labels),
                              "actions_b_minus_a": b["actions"] - a["actions"]}
    result = {"protocol_sha256": flow.digest(path), "arms": results, "pairs": pairs}
    output = batch / "comparison.json"
    if output.exists():
        if flow.read_json(output) != result:
            raise ValueError("Existing comparison differs from the saved diagnosis artifacts.")
    else:
        flow.write_new(output, result)
    print(output.relative_to(flow.ROOT).as_posix())


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--batch-name", required=True)
    args = parser.parse_args()
    try:
        compare(args.batch_name)
    except (OSError, RuntimeError, ValueError) as error:
        parser.exit(1, str(error) + "\n")
