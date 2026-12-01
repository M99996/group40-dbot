"""Audit five recorded cases using isolated native function bodies and no network."""

import argparse
import ast
from collections import Counter
import copy
from datetime import datetime, timezone
import hashlib
import json
import math
from pathlib import Path
import re
import sys
import warnings

import numpy as np
import yaml

if not __package__:
    sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from evaluate_offline import DEFAULT_PROTOCOL, score_prediction
from result_paths import CASE2_RESTORED_SUMMARY, ROOT, case2_run_directory

SOURCE = ROOT / "third_party/DB-GPT"


def sha256(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def block_network(event, args):
    if event in {"socket.connect", "socket.getaddrinfo", "http.client.connect", "urllib.Request"}:
        raise RuntimeError("Network access is forbidden during the offline audit: " + event)


def native_function(relative, name, namespace, *, owner=None):
    path = SOURCE / relative
    tree = ast.parse(path.read_text(encoding="utf-8"))
    definitions = tree.body
    if owner is not None:
        definitions = next(item.body for item in definitions
                           if isinstance(item, ast.ClassDef) and item.name == owner)
    node = next(item for item in definitions
                if isinstance(item, (ast.FunctionDef, ast.AsyncFunctionDef)) and item.name == name)
    module = ast.Module(body=[node], type_ignores=[])
    exec(compile(module, str(path), "exec"), namespace)
    return namespace[name]


def native_helpers():
    detector = native_function("multiagents/tools/metric_monitor/anomaly_detection.py",
                               "detect_anomalies", {"np": np})
    namespace = {"math": math, "re": re}
    for name in ["flatten_metric_values", "cpu_alert_observations", "lookup_recorded_metric"]:
        native_function("prometheus_service_docker/metric_data.py", name, namespace)
    return detector, namespace["lookup_recorded_metric"], namespace["flatten_metric_values"]


def native_top_five(values, detector):
    path = SOURCE / "multiagents/tools/metric_monitor/anomaly_analysis.py"
    tree = ast.parse(path.read_text(encoding="utf-8"))
    function = next(node for node in tree.body if isinstance(node, ast.FunctionDef)
                    and node.name == "metric_analysis_results")
    loop = next(node for node in function.body if isinstance(node, ast.For)
                and ast.unparse(node.target) == "(metric_name, metric_values)")
    namespace = {"detailed_metrics": values, "top5_abnormal_metrics": {},
                 "top5_abnormal_metrics_map": {}, "detect_anomalies": detector,
                 "processed_values": lambda data, language: data,
                 "np": np, "LANGUAGE": "en"}
    try:
        exec(compile(ast.Module(body=[loop], type_ignores=[]), str(path), "exec"), namespace)
        error = None
    except (ValueError, KeyError) as exc:
        error = type(exc).__name__ + ": " + str(exc)
    return {"selected": list(namespace["top5_abnormal_metrics"]),
            "tracked_scores": {name: float(score) for name, score in
                               namespace["top5_abnormal_metrics_map"].items()}, "error": error}


def detector_audit(detector):
    samples = {
        "constant_zero": np.zeros(60), "constant_high": np.full(60, 99.0),
        "unique_ramp": np.arange(60.0),
        "unique_large_spike": np.r_[np.arange(59.0) / 100, 1e9],
        "alternating_two_values": np.tile([0.0, 1.0], 30),
    }
    results = {}
    for name, values in samples.items():
        statistic, abnormal = detector(values)
        results[name] = {"statistic": float(statistic), "abnormal": bool(abnormal)}
    tied = np.array([0.0] * 30 + list(range(1, 31)))
    left, right = detector(tied)[0], detector(tied[::-1])[0]
    scores = [0.1, 0.2, 0.3, 0.4, 0.5, 0.15, 0.25]
    values = {f"m{i + 1}": [score] for i, score in enumerate(scores)}
    actual = native_top_five(values, lambda data: (float(data[0]), True))
    expected = sorted(values, key=lambda name: -values[name][0])[:5]
    exhaustion = native_top_five({f"m{i}": [i / 20] for i in range(1, 12)},
                                 lambda data: (float(data[0]), True))
    assert results["constant_zero"]["abnormal"]
    assert not results["unique_large_spike"]["abnormal"]
    assert left == right
    assert set(actual["selected"]) != set(expected)
    assert exhaustion["error"] is not None
    return {
        "synthetic_series": results, "temporal_order_changes_score": bool(left != right),
        "algebraic_statistic": "(largest equal-value multiplicity - 1) / sample_count",
        "interpretation": "Tie multiplicity, not a fitted normal CDF or a temporal change detector.",
        "top_five_wrong_selection": {"input_scores": values, "native": actual, "expected": expected},
        "top_five_exhausted_score_map": exhaustion,
        "scope": "Synthetic probes isolate unchanged native code; no diagnostic logic was repaired.",
    }


def audit_case(path, detector, lookup, flatten, queries):
    case = json.loads(path.read_text(encoding="utf-8"))
    start, end = int(case["start_time"]), int(case["end_time"])
    display_start = datetime.strptime(case["start_timestamp"], "%Y-%m-%d %H:%M:%S").replace(tzinfo=timezone.utc)
    display_end = datetime.strptime(case["end_timestamp"], "%Y-%m-%d %H:%M:%S").replace(tzinfo=timezone.utc)
    alerts = []
    for group in case["alerts"]:
        for alert in group["alerts"]:
            began = datetime.fromisoformat(alert["startsAt"].replace("Z", "+00:00")).timestamp()
            ended = datetime.fromisoformat(alert["endsAt"].replace("Z", "+00:00")).timestamp()
            alerts.append({"name": alert["labels"]["alertname"],
                           "description": alert["annotations"]["description"].strip(),
                           "start_utc": alert["startsAt"], "end_utc": alert["endsAt"],
                           "overlaps_epoch_window": max(start, began) <= min(end, ended),
                           "start_offset_from_case_seconds": began - start})
    metrics, group_selection = [], {}
    for group, series in case["exceptions"].items():
        for name, values in series.items():
            observation = lookup(case, name)
            statistic, abnormal = detector(np.array(observation["values"]))
            ties = (max(Counter(values).values()) - 1) / len(values)
            assert math.isclose(float(statistic), ties, abs_tol=1e-12)
            metrics.append({"group": group, "name": name, "lookup_status": observation["status"],
                            "samples": len(values), "timestamps_recorded": bool(observation["timestamps"]),
                            "unit": observation["unit"], "min": min(values), "max": max(values),
                            "constant": len(set(values)) == 1, "native_abnormal": bool(abnormal),
                            "native_statistic": float(statistic)})
        detailed, missing = {}, []
        configured = list(queries[group + "_metrics"])
        if group == "cpu":
            configured.append("cpu_usage")
        for query in configured:
            observation = lookup(case, query, queries.get(query, query))
            if observation["status"] == "available":
                detailed[observation["storage_key"]] = observation["values"]
            else:
                missing.append(query)
        selected = native_top_five(detailed, detector)
        group_selection[group] = {"configured_queries": len(configured),
                                  "available_series": len(detailed), "unavailable_queries": missing,
                                  "abnormal_series": sum(bool(detector(np.array(v))[1]) for v in detailed.values()),
                                  "native_top_five": selected}
    cpu = lookup(case, "cpu_usage", queries["cpu_usage"])
    memory = lookup(case, "memory_usage", queries["memory_usage"])
    flat = flatten(case)
    all_names = [name for series in case["exceptions"].values() for name in series]
    issues = ["missing_per_sample_timestamps", "legacy_metric_units_unspecified",
              "ground_truth_and_injection_fields_present_in_file"]
    if cpu["status"] != "available":
        issues.append("cpu_utilization_missing")
    if not any(alert["overlaps_epoch_window"] for alert in alerts):
        issues.append("alert_and_epoch_windows_do_not_overlap")
    return {
        "case_id": path.stem, "source_path": path.relative_to(ROOT).as_posix(),
        "source_sha256": sha256(path), "reference_labels": case["labels"],
        "structurally_replayable": bool(flat) and end > start,
        "epoch_start_utc": datetime.fromtimestamp(start, timezone.utc).isoformat(),
        "epoch_end_utc": datetime.fromtimestamp(end, timezone.utc).isoformat(),
        "duration_seconds": end - start,
        "display_time_minus_epoch_seconds": [display_start.timestamp() - start, display_end.timestamp() - end],
        "sample_lengths": sorted({row["samples"] for row in metrics}),
        "spacing_if_uniform_endpoints_assumed_seconds": sorted({(end - start) / (row["samples"] - 1) for row in metrics}),
        "spacing_is_verified": False, "alerts": alerts,
        "metric_group_counts": {group: len(series) for group, series in case["exceptions"].items()},
        "flattened_key_collisions": len(all_names) - len(set(all_names)),
        "cpu_usage": {key: value for key, value in cpu.items() if key not in {"values", "timestamps"}},
        "memory_usage_status": memory["status"],
        "workload_templates": len(case["workload"]), "slow_query_count": len(case["slow_queries"]),
        "metrics": metrics, "group_selection": group_selection, "issues": issues,
        "evaluation_eligibility": "Development replay only; reference agreement is not verified physical root cause.",
    }


def exposure_audit(cases, flatten):
    reads, unparsed = [], []
    for path in [SOURCE / "run_diagnose.py", *(SOURCE / "multiagents").rglob("*.py")]:
        try:
            with warnings.catch_warnings():
                warnings.simplefilter("ignore", SyntaxWarning)
                tree = ast.parse(path.read_text(encoding="utf-8"))
        except SyntaxError as exc:
            unparsed.append({"path": path.relative_to(ROOT).as_posix(),
                             "line": exc.lineno, "error": exc.msg})
            continue
        for node in ast.walk(tree):
            if (isinstance(node, ast.Attribute) and node.attr == "labels"
                    and isinstance(node.value, ast.Name) and node.value.id == "args"
                    and isinstance(node.ctx, ast.Load)):
                reads.append({"path": path.relative_to(ROOT).as_posix(), "line": node.lineno})
    projections = []
    for case in cases:
        changed = copy.deepcopy(case)
        changed.update(labels=["__AUDIT_REFERENCE__"], command="__AUDIT_COMMAND__",
                       script="__AUDIT_SCRIPT__", description="__AUDIT_DESCRIPTION__")
        def project(item):
            return {key: item[key] for key in ["alerts", "start_time", "end_time", "workload", "slow_queries"]} | {
                "metrics": flatten(item)}
        projections.append(project(case) == project(changed))
    history = []
    original = cases[1]
    for run_id in ["20261105T201559128404Z", "20261113T065744957684Z", "20261113T073708312842Z"]:
        path = case2_run_directory(run_id) / "api_calls.jsonl"
        if not path.exists():
            history.append({"run_id": run_id, "available_locally": False})
            continue
        rows = [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines() if line.strip()]
        texts = ["\n".join(message.get("content", "") for message in row["messages"]
                           if isinstance(message.get("content"), str)) for row in rows]
        exact_hits = {field: [i + 1 for i, text in enumerate(texts) if original[field] in text]
                      for field in ["command", "script", "description"]}
        history.append({"run_id": run_id, "available_locally": True, "saved_requests": len(rows),
                        "exact_source_field_hits_in_requests": exact_hits, "log_sha256": sha256(path)})
    return {
        "raw_cases_contain_answer_fields": True,
        "entry_point_copies_labels_to_args": "run_diagnose.py:77-80",
        "args_labels_loads_in_entry_and_multiagents_ast": reads,
        "modules_unparseable_by_host_python": unparsed,
        "documented_evidence_projection_unchanged_by_sentinels": projections,
        "projection_limitation": "Checks documented field boundaries, not five new end-to-end agent executions.",
        "saved_request_checks": history,
        "finding": "No active args.labels reader or exact injection-field request exposure found in the inspected path/logs.",
        "limits": "Only case 2 has saved live requests. Unparseable optional modules are listed. Semantic leakage and new tool paths require future boundary checks.",
        "taxonomy": "Reporter supplies all candidates independent of the case answer; candidate text alone is not leakage.",
        "workload_note": "CREATE INDEX and SQL counts are recorded observations, not removed merely for resembling a label.",
    }


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--output", type=Path, default=ROOT / "results/offline-audit-20261126/audit.json")
    options = parser.parse_args()
    if options.output.exists():
        parser.error("Choose a new output path; existing audit results are never overwritten.")
    sys.addaudithook(block_network)
    detector, lookup, flatten = native_helpers()
    metrics_path = SOURCE / "prometheus_service_docker/prometheus_metrics.yaml"
    raw = yaml.safe_load(metrics_path.read_text(encoding="utf-8"))
    queries = {name: [entry["query"] for entry in value] if isinstance(value, list) else value["query"]
               for name, value in raw.items()}
    paths = [SOURCE / "test_cases" / f"testing_cases_{i}.json" for i in range(1, 6)]
    rows = [audit_case(path, detector, lookup, flatten, queries) for path in paths]
    protocol = json.loads(DEFAULT_PROTOCOL.read_text(encoding="utf-8"))
    for row, frozen in zip(rows, protocol["cases"]):
        assert row["case_id"] == frozen["case_id"]
        assert row["source_sha256"] == frozen["source_sha256"]
        assert row["reference_labels"] == frozen["reference_labels"]
    summary_path = CASE2_RESTORED_SUMMARY
    summary = json.loads(summary_path.read_text(encoding="utf-8"))
    assert summary["input_sha256"] == rows[1]["source_sha256"]
    saved = score_prediction({"case_id": "testing_cases_2", "status": "completed",
                              "labels": summary["label_response"], "root_cause": summary["root_cause"]},
                             rows[1]["reference_labels"], protocol["label_vocabulary"])
    report = {
        "audit_date": "2026-11-26", "network": "All socket connection and DNS audit events are rejected.",
        "model_calls": 0, "embedding_calls": 0, "git_commands": 0,
        "execution": "AST-extracted numerical/lookup bodies; no full pipeline imports, database, or index access.",
        "python": sys.version, "numpy": np.__version__, "pyyaml": yaml.__version__,
        "scope": "Five bundled development cases; no independent test-set claims.",
        "protocol_sha256": sha256(DEFAULT_PROTOCOL), "cases": rows,
        "detector_and_selection": detector_audit(detector),
        "answer_exposure": exposure_audit([json.loads(path.read_text(encoding="utf-8")) for path in paths], flatten),
        "existing_restored_run_label_score": saved,
        "existing_run_score_limit": "Retrospective illustration; not a new run or a five-case aggregate.",
        "source_function_hashes": {relative: sha256(SOURCE / relative) for relative in [
            "multiagents/tools/metric_monitor/anomaly_detection.py",
            "multiagents/tools/metric_monitor/anomaly_analysis.py", "prometheus_service_docker/metric_data.py",
            "run_diagnose.py", "multiagents/agents/reporter.py", "multiagents/environments/dba.py"]},
    }
    options.output.parent.mkdir(parents=True, exist_ok=True)
    options.output.write_text(json.dumps(report, indent=2, allow_nan=False) + "\n", encoding="utf-8")
    print(json.dumps({"output": options.output.relative_to(ROOT).as_posix(),
                      "case_count": len(rows), "model_calls": 0,
                      "cases": [{"case": row["case_id"], "metrics": len(row["metrics"]),
                                 "lengths": row["sample_lengths"], "issues": row["issues"]} for row in rows]}, indent=2))


if __name__ == "__main__":
    main()
