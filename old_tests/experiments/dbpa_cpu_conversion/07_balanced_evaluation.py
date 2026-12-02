"""Prepare, run, or score the six-group DBPA evaluation."""

import argparse
from concurrent.futures import ThreadPoolExecutor
import json
from pathlib import Path
import runpy

from balanced_inputs import BUSY, STREAK, index_files, prepare, result_path
from dbpa import sha256
from evaluate_offline import parse_labels, score_prediction
from five_case_baseline.analysis_report import load_jsonl
from five_case_baseline import workflow as flow


HERE = Path(__file__).resolve().parent
RUNTIME = HERE / "balanced_runtime.py"
DIAGNOSIS = runpy.run_path(str(HERE / "05_run_luna.py"))
COMPARISON = runpy.run_path(str(HERE / "06_compare_luna.py"))


def validate_plan(output):
    plan = flow.read_json(output / "protocol.json")
    if plan["protocol_id"] != "dbpa-balanced-evaluation-v1":
        raise ValueError("Unexpected evaluation protocol.")
    for name, expected in plan["source_sha256"].items():
        if sha256(flow.ROOT / name) != expected:
            raise ValueError("A frozen source changed: " + name)
    for case in plan["cases"].values():
        path = (flow.ROOT / case["source_path"]).resolve()
        if not path.is_relative_to(output) or sha256(path) != case["source_sha256"]:
            raise ValueError("A planned input changed: " + case["case_id"])
    if (flow.existing_index()["saved_status_sha256"] != plan["ada_build_sha256"]
            or index_files() != plan["ada_index_files"]):
        raise ValueError("The original Ada index changed after preparation.")
    return plan


def completed(case, plan):
    directory = (flow.ROOT / case["source_path"]).parent
    return DIAGNOSIS["completed_case"](directory, case, plan)


def run_one(case, plan):
    source = flow.ROOT / case["source_path"]
    directory = source.parent
    result = completed(case, plan)
    if result is None:
        prefix = f"attempt-{len(list(directory.glob('attempt-*.log'))) + 1:02d}"
        code = flow.invoke(
            flow.runner_command(flow.container_path(RUNTIME), "--case", flow.container_path(source),
                                "--status-file", flow.container_path(directory / (prefix + "-status.json")),
                                "--timeout", "900"),
            log=directory / (prefix + ".log"),
        )
        result = completed(case, plan)
        if result is None:
            print(f"INCOMPLETE {case['group']} {case['case_id']} (exit {code})", flush=True)
            return False
    raw, status = result
    (directory / "diagnosis.md").write_bytes((raw / "diagnosis.md").read_bytes())
    print(f"COMPLETE {case['group']} {case['case_id']} {status['run_id']}", flush=True)
    return True


def result_from_trace(case, plan):
    found = completed(case, plan)
    if found is None:
        raise ValueError("The planned diagnosis is incomplete: " + case["case_id"])
    raw, status = found
    calls = load_jsonl(raw / "api_calls.jsonl")
    if len(calls) != status["api_calls"] or any(call["model"] != status["model"] for call in calls):
        raise ValueError("The raw trace disagrees with the saved runtime: " + case["case_id"])
    refined = COMPARISON["reply"](calls, "refine_root_cause")
    labels = COMPARISON["reply"](calls, "label")
    recorded, direct, _ = COMPARISON["model_observations"](calls)
    source = flow.read_json(raw / "input.json")
    if source["alerts"] != [] or source["workload"] != {} or source["slow_queries"] != []:
        raise ValueError("The replay contains unplanned evidence: " + case["case_id"])
    values = {key: item["values"] for key, item in source["metric_series"].items()} | source["exceptions"]["cpu"]
    for entry in recorded.values():
        COMPARISON["verify_metric_summary"](case["case_id"], entry["value"], values)
    final_metrics = []
    for message in calls[refined["line"] - 1]["messages"]:
        _, heading, rest = (message.get("content") or "").partition(COMPARISON["REPORT_METRICS"])
        if heading:
            final_metrics.extend(json.loads(rest.splitlines()[0]))
    for metric in final_metrics:
        if metric.get("sample_count", 0) > 0 and metric["metric"] in values:
            COMPARISON["verify_metric_summary"](case["case_id"], metric, values)
    markers = (case["case_id"], "source_label_name", "source_markers", "source_record_index", "archive_member")
    if any(marker in (message.get("content") or "") for call in calls for message in call["messages"]
           for marker in markers):
        raise ValueError("Evaluation metadata appeared in a model request: " + case["case_id"])
    directory = (flow.ROOT / case["source_path"]).parent
    report = directory / "diagnosis.md"
    if not report.is_file() or sha256(report) != sha256(raw / "diagnosis.md"):
        raise ValueError("The case report differs from its raw artifact: " + case["case_id"])
    peak_observation = {name: recorded[name]["value"]["maximum"] for name in (BUSY, STREAK) if name in recorded}
    return {
        "case_id": case["case_id"], "group": case["group"], "source_label_name": case["source_label_name"],
        "status": status["status"], "input_sha256": status["input_sha256"],
        "report": report.relative_to(flow.ROOT).as_posix(), "raw_directory": status["artifacts_directory"],
        "labels": labels["response"], "label_response_line": labels["line"],
        "root_cause": COMPARISON["root_cause_text"](report.read_text(encoding="utf-8")),
        "refine_root_cause_line": refined["line"],
        "measured_metrics_in_expert_requests": sorted(recorded),
        "measured_metrics_in_final_request": sorted({row["metric"] for row in final_metrics
                                                     if row.get("sample_count", 0) > 0}),
        "expected_max_busy_percent": case["max_busy_percent"],
        "expected_max_cpu_streak_seconds": case["max_cpu_streak_seconds"],
        "cpu_peaks_in_expert_requests": peak_observation,
        "direct_metric_observations": direct,
        "retrievals": len(status.get("retrieval_hit_counts", [])),
        "retrievals_with_hits": sum(n > 0 for n in status.get("retrieval_hit_counts", [])),
        "api_calls": status["api_calls"], "tokens": status["total_tokens"], "elapsed_seconds": status["elapsed_seconds"],
    }


def check_smoke(plan):
    for case_id in plan["run_order"][:len(plan["groups"])]:
        row = result_from_trace(plan["cases"][case_id], plan)
        if (set(row["measured_metrics_in_expert_requests"]) != set(plan["metrics"])
                or not set(plan["metrics"]).issubset(row["measured_metrics_in_final_request"])):
            raise ValueError("The smoke report path did not expose every planned metric for " + case_id)
    print("SMOKE VERIFIED: one case per group reached the model and reporter with all planned metrics.", flush=True)


def run_phase(output, phase, jobs):
    plan = validate_plan(output)
    cut = len(plan["groups"])
    order = plan["run_order"][:cut] if phase == "smoke" else plan["run_order"][cut:]
    with flow.diagnosis_lock(output):
        if phase == "remaining":
            check_smoke(plan)
        if any(completed(plan["cases"][case_id], plan) is None for case_id in order):
            flow.inspect_runtime(output, plan, flow.invoke, phase)
            flow.require_command(flow.compose("up", "-d", "--wait", "postgres"), flow.invoke)
        with ThreadPoolExecutor(max_workers=jobs) as executor:
            completion = list(executor.map(lambda case_id: run_one(plan["cases"][case_id], plan), order))
        if not all(completion):
            raise RuntimeError("A case did not finish. Completed cases will be reused on retry.")
        if phase == "smoke":
            check_smoke(plan)


def score(output):
    plan = validate_plan(output)
    vocabulary = flow.read_json(flow.DEFAULT_PROTOCOL)["label_vocabulary"]
    rows = []
    for case_id in plan["run_order"]:
        case = plan["cases"][case_id]
        row = result_from_trace(case, plan)
        reference = case["reference_labels"]
        if reference:
            row["label_score"] = score_prediction(row, reference, vocabulary)
        else:
            row["label_score"] = None
        try:
            row["parsed_labels"], row["duplicate_labels"] = parse_labels(row["labels"])
            row["valid_label_format"] = True
        except ValueError:
            row.update(parsed_labels=None, duplicate_labels=None, valid_label_format=False)
        row["normal_false_alarm"] = (bool(row["parsed_labels"]) if row["valid_label_format"] else None
                                     ) if reference == [] else None
        rows.append(row)
    groups = {}
    for group in plan["groups"]:
        cases = [row for row in rows if row["group"] == group]
        scores = [row["label_score"] for row in cases if row["label_score"] is not None]
        groups[group] = {
            "completed": len(cases), "valid_label_format": sum(row["valid_label_format"] for row in cases),
            "exact_matches": sum(row["exact_match"] for row in scores) if scores else None,
            "label_scored_cases": len(scores),
            "normal_false_alarms": sum(row["normal_false_alarm"] is True for row in cases)
            if group == "normal" else None,
        }
    payload = {"protocol_sha256": sha256(output / "protocol.json"), "groups": groups, "cases": rows}
    path = output / "score.json"
    if path.exists() and flow.read_json(path) != payload:
        raise ValueError("The recomputed score differs from the saved score.")
    if not path.exists():
        flow.write_new(path, payload)
    print(json.dumps(groups, indent=2))
    print("SCORE:", path.relative_to(flow.ROOT).as_posix())


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("stage", choices=("prepare", "smoke", "remaining", "score"))
    parser.add_argument("--batch-name", required=True)
    parser.add_argument("--run-name", required=True)
    parser.add_argument("--jobs", choices=(1, 2, 3, 4), type=int, default=1)
    args = parser.parse_args()
    output = result_path(args.batch_name, args.run_name)
    try:
        if args.stage == "prepare":
            prepare(args.batch_name, args.run_name)
        elif args.stage == "score":
            score(output)
        else:
            run_phase(output, args.stage, args.jobs)
    except (OSError, RuntimeError, ValueError) as error:
        parser.exit(1, str(error) + "\n")


if __name__ == "__main__":
    main()
