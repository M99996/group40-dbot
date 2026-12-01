"""Compare the CPU evidence available in two frozen recorded diagnoses."""

import argparse
from copy import deepcopy
from datetime import datetime, timedelta
import hashlib
import json
from pathlib import Path
import re
import sys
import time
from types import SimpleNamespace

from dateutil import parser, tz
import yaml

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from evaluate_offline import parse_labels
from offline_audit.audit_cases_offline import block_network, native_function, native_helpers
from prepare_runtime import SOURCE, diagnostic_input_bytes
from result_paths import ROOT


BASELINE = ROOT / "results/five_case_baseline/action-retry-01"
RESULTS = ROOT / "results/cpu_evidence_ablation"
CASE_NUMBERS = (2, 5)
CPU_READING = re.compile(r"(node:ins:cpu_usage\[[^\]]*\]\s*=\s*)(\d+(?:\.\d+)?)(?=\s*(?:>|$))")


def digest(body):
    return hashlib.sha256(body).hexdigest()


def frozen_bytes(path, hashes):
    body = path.read_bytes()
    name = path.relative_to(ROOT).as_posix()
    if digest(body) != hashes.get(name):
        raise ValueError("Saved artifact differs from its archived hash: " + name)
    return body


def mask_cpu_series(case, query):
    masked = deepcopy(case)
    keys = {"cpu_usage", query, query.split("{")[0]}
    removed = []
    for name in list(masked["exceptions"]):
        values = masked["exceptions"][name]
        if name in keys and isinstance(values, list):
            del masked["exceptions"][name]
            removed.append(f"/exceptions/{name}")
        elif isinstance(values, dict):
            for key in sorted(values.keys() & keys):
                del values[key]
                removed.append(f"/exceptions/{name}/{key}")
    series = masked.get("metric_series", {})
    for key in sorted(series.keys() & keys):
        del series[key]
        removed.append(f"/metric_series/{key}")
    return masked, removed


def mask_cpu_alert_value(case):
    masked = deepcopy(case)
    fields = []
    for i, group in enumerate(masked.get("alerts", [])):
        annotations = [(f"/alerts/{i}/commonAnnotations", group.get("commonAnnotations", {}))]
        annotations.extend((f"/alerts/{i}/alerts/{j}/annotations", event.get("annotations", {}))
                           for j, event in enumerate(group.get("alerts", [])))
        for path, annotation in annotations:
            description = annotation.get("description", "")
            reading = CPU_READING.search(description)
            if reading is None:
                continue
            annotation["description"] = CPU_READING.sub(r"\g<1>[withheld]", description)
            fields.append(path + "/description")
            summary = annotation.get("summary", "")
            value = re.escape(reading.group(2))
            changed = re.sub(r"(?<!\S)" + value + r"(?!\S)", "[withheld]", summary)
            if summary != changed:
                annotation["summary"] = changed
                fields.append(path + "/summary")
    return masked, fields


def saved_cpu_observations(calls):
    for row in calls:
        for message in row["messages"]:
            for line in (message.get("content") or "").splitlines():
                text = line.strip()
                if text.startswith('Observation: {"metric": "cpu_usage"'):
                    yield json.loads(text.removeprefix("Observation: "))


def compare_case(number, case, hashes, cpu_query, lookup, flatten, format_alert):
    status_path = BASELINE / f"case-{number}-status.json"
    status = json.loads(frozen_bytes(status_path, hashes))
    run = (ROOT / status["artifacts_directory"]).resolve()
    if (run.parent != (ROOT / "results/private").resolve() or run.name != status["run_id"]
            or status["case_id"] != case["case_id"] or status["status"] != "completed"):
        raise ValueError("The archived case status does not identify a completed private run.")
    input_path, report_path, calls_path = (run / name for name in ("input.json", "diagnosis.md", "api_calls.jsonl"))
    raw = frozen_bytes(input_path, hashes)
    if digest(raw) != case["source_sha256"]:
        raise ValueError("The archived input differs from the frozen source case.")
    report = frozen_bytes(report_path, hashes)
    calls = [json.loads(line) for line in frozen_bytes(calls_path, hashes).splitlines()]
    labels = [(i, row["response"]) for i, row in enumerate(calls, 1) if row["task"] == "label"]
    (label_line, label_response), = labels
    predicted, _ = parse_labels(label_response)
    reference, _ = parse_labels(case["reference_labels"])

    recorded = json.loads(diagnostic_input_bytes(json.loads(raw)))
    series_masked, observations_removed = mask_cpu_series(recorded, cpu_query)
    alert_masked, alert_fields = mask_cpu_alert_value(recorded)
    conditions = {
        "recorded": recorded,
        "cpu_series_masked": series_masked,
        "cpu_alert_value_masked": alert_masked,
    }
    variants, files = {}, {}
    for name, evidence in conditions.items():
        payload = diagnostic_input_bytes(evidence)
        input_hash = digest(payload)
        filename = next((path for path, body in files.items() if body == payload),
                        f"01_inputs/case-{number}-{name}.json")
        files[filename] = payload
        scope = {"anomaly": dict(evidence, exceptions=flatten(evidence)),
                 "json": json, "lookup_recorded_metric": lookup, "prometheus_metrics": {"cpu_usage": cpu_query},
                 "record_metric_observations": lambda _: None}
        tool = native_function("multiagents/tools/metric_monitor/api.py", "whether_is_abnormal_metric", scope)
        observation = lookup(evidence, "cpu_usage", cpu_query)
        if observation["status"] != "missing_data":
            raise ValueError("The recorded-case protocol expects a missing CPU time series in all variants.")
        variants[name] = {"input": filename, "input_sha256": input_hash,
                          "formatted_alerts": [format_alert(group)[0] for group in evidence["alerts"]],
                          "cpu_tool_result": json.loads(tool(0, 0, "cpu_usage", enable_prometheus=False))}

    historical_tool = variants["recorded"]["cpu_tool_result"]
    if historical_tool not in saved_cpu_observations(calls):
        raise ValueError("The offline CPU tool did not reproduce an observation in the saved transcript.")

    if observations_removed or variants["recorded"] != variants["cpu_series_masked"]:
        raise ValueError("The frozen historical cases should already lack a CPU series.")
    before = historical_tool["alert_observations"]
    after = variants["cpu_alert_value_masked"]["cpu_tool_result"]["alert_observations"]
    if (len(before), len(after), len(alert_fields)) != ((1, 0, 4) if number == 2 else (0, 0, 0)):
        raise ValueError("The numeric alert treatment differs from the frozen design.")

    return {"case_id": case["case_id"], "run_id": status["run_id"], "archive": {
                "input_sha256": digest(raw), "diagnosis_sha256": digest(report),
                "api_transcript_sha256": hashes[calls_path.relative_to(ROOT).as_posix()],
                "label_response_line": label_line, "recorded_cpu_tool_result_reproduced": True},
            "fixed_report": {"predicted_labels": predicted, "reference_labels": reference,
                             "cpu_contention_matches_reference": "cpu contention" in set(predicted) & set(reference),
                             "review_basis": "Worked review of the fixed CPU claim under rubric v0.1.",
                             "cpu_process_credit_per_condition": {name: 0 for name in conditions}},
            "cpu_series_fields_removed": observations_removed, "cpu_alert_fields_masked": alert_fields,
            "conditions": variants}, files


def main():
    args = argparse.ArgumentParser(description=__doc__)
    args.add_argument("--batch-name", required=True)
    name = args.parse_args().batch_name
    if not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9_.-]*", name):
        args.error("Use a batch name containing letters, digits, dots, underscores, or hyphens.")
    output = RESULTS / name
    if output.exists():
        args.error("Choose a new batch name. Existing results are preserved.")
    sys.addaudithook(block_network)
    hashes = json.loads((BASELINE / "analysis-summary.json").read_bytes())["source_artifact_sha256"]
    source_protocol = frozen_bytes(BASELINE / "protocol.json", hashes)
    protocol = json.loads(source_protocol)
    metric_config = SOURCE / "prometheus_service_docker/prometheus_metrics.yaml"
    cpu_query = yaml.safe_load(metric_config.read_bytes())["cpu_usage"]["query"]
    _, lookup, flatten = native_helpers()
    # Format the alert at UTC as in the recorded Linux runner.
    clock = SimpleNamespace(localtime=time.gmtime, strftime=time.strftime)
    alert = native_function("multiagents/environments/dba.py", "extract_alert_info",
                            dict(json=json, re=re, datetime=datetime, timedelta=timedelta, parser=parser, tz=tz, time=clock))
    rows, files = [], {}
    for number in CASE_NUMBERS:
        row, inputs = compare_case(number, protocol["cases"][number - 1], hashes, cpu_query, lookup, flatten, alert)
        rows.append(row)
        files.update(inputs)

    design = {"protocol_id": "dbot-recorded-cpu-evidence-v1",
              "source_batch": BASELINE.relative_to(ROOT).as_posix(),
              "source_protocol_sha256": digest(source_protocol),
              "case_ids": [row["case_id"] for row in rows],
              "primary_contrast": ["recorded", "cpu_series_masked"],
              "secondary_contrast": ["recorded", "cpu_alert_value_masked"],
              "retained_evidence": ["same recorded times", "alert type and threshold", "load and process metrics",
                                    "workload and slow queries"],
              "method": "Offline native CPU check and alert formatter. The published report and labels are fixed.",
              "new_diagnoses": 0, "model_requests": 0, "embedding_requests": 0}
    comparison = {"protocol_id": design["protocol_id"], "cases": rows,
                  "cpu_time_series_effect": "not_estimable_from_these_cases",
                  "case_2_alert_value_effect": "the numeric annotation is removed from the tool evidence",
                  "case_5_alert_value_effect": "the inputs are identical"}
    for filename, value in (("protocol.json", design), ("comparison.json", comparison)):
        files[filename] = (json.dumps(value, indent=2, ensure_ascii=False) + "\n").encode("utf-8")
    files["analysis.md"] = report_text(rows).encode("utf-8")

    output.mkdir(parents=True, exist_ok=False)
    for filename, body in files.items():
        path = output / filename
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(body)
    print(output.relative_to(ROOT).as_posix())


def report_text(rows):
    lines = [
        "# CPU evidence comparison for Cases 2 and 5",
        "",
        "Both archived cases contain zero usable CPU utilization samples.",
        "Masking a CPU series produced byte-identical inputs in both cases. The",
        "effect of having a measured CPU series remains untested.",
        "",
        "## Observed results",
        "",
        "| Case | CPU samples recorded and masked | CPU alert value recorded and masked | CPU claim process credit |",
        "| --- | --- | --- | --- |",
    ]
    for number, row in zip(CASE_NUMBERS, rows):
        original = row["conditions"]["recorded"]["cpu_tool_result"]
        series_masked = row["conditions"]["cpu_series_masked"]["cpu_tool_result"]
        values = original["alert_observations"]
        value = f"{values[0]['percent']:g}% to withheld" if values else "Absent in both inputs"
        lines.append(f"| {number} | {original['sample_count']} to {series_masked['sample_count']} | {value} | 0 in all variants |")
    lines.extend([
        "", "### Case 2", "",
        "The original CPU check returned `missing_data` with a separate 99%",
        "alert annotation. The numeric mask removes the value from the alert",
        "text and from the tool's `alert_observations`. The CPU alert type,",
        "70% threshold, load, process counts, and workload remain available.",
        "The archived report's claim about the exact reading can be checked",
        "only in the recorded input. CPU contention stays unconfirmed in both",
        "conditions. The fixed `CPU CONTENTION` label is extra under the frozen",
        "reference, which lists `highly deletes`.",
        "",
        "### Case 5", "",
        "The alert concerns normalized load, and both CPU masks leave its",
        "input byte-identical. The fixed CPU contention label matches the",
        "reference and earns zero process credit. Load and runnable activity",
        "support investigating system pressure, while measured utilization",
        "and attribution to the SQL workload remain unavailable.",
        "",
        "The comparison replays native evidence handling and holds the saved",
        "report and labels fixed. The output measures evidence availability,",
        "with zero new diagnostic model or embedding requests.",
        "[Saved reports](../../five_case_baseline/action-retry-01/analysis.txt) ·",
        "[Process rubric](../../process_evaluation/01_root_cause_rubric.md)",
        "",
        "Use [comparison.json](comparison.json) for the input hashes, actual",
        "tool returns, and exact fields changed. Identical conditions refer",
        "to the same saved input file.",
    ])
    return "\n".join(lines) + "\n"


if __name__ == "__main__":
    main()
