"""Prepare blinded process-review packets from saved diagnosis runs."""

import argparse
from collections import Counter
import json
from pathlib import Path
import runpy
from tempfile import NamedTemporaryFile

from diagnosis import sha256
from paths import OLD_EXPERIMENTS, valid_id
from trace_review import (
    DATABASE,
    EXPERT_HEADINGS,
    METRICS,
    audit_trace,
    expert_observations,
    json_block,
    model_messages,
    read_records,
    saved_input,
    stage_call,
)


RUBRIC_VERSION = "0.2"
LABEL_RULES = runpy.run_path(str(OLD_EXPERIMENTS / "evaluate_offline.py"))
PARSE_LABELS = LABEL_RULES["parse_labels"]
NORMALIZE_LABEL = LABEL_RULES["normalize_label"]
REFERENCE_FIELDS = {
    "archive_member", "benchmark_label", "case_id", "condition", "expected_labels",
    "ground_truth", "ground_truth_labels", "label_status", "reference_labels",
    "source_label_name", "source_markers", "source_record_index",
}


def evidence_value(value):
    if isinstance(value, dict):
        return {key: evidence_value(item) for key, item in value.items()
                if key.casefold() not in REFERENCE_FIELDS}
    if isinstance(value, list):
        return [evidence_value(item) for item in value]
    return value


def recorded_metrics(source):
    locations = {}
    for name, group in source.get("exceptions", {}).items():
        if isinstance(group, dict):
            locations.update({metric: ["exceptions", name, metric] for metric in group})
        elif isinstance(group, list):
            locations[name] = ["exceptions", name]

    structured = source.get("metric_series", {})
    observations = {}
    for name in sorted(locations.keys() | structured.keys()):
        series = METRICS["lookup_recorded_metric"](source, name)
        key = series.get("storage_key", name)
        entry = structured.get(key)
        if key in locations and not (isinstance(entry, dict) and entry.get("values")):
            field = locations[key]
        else:
            field = ["metric_series", key]
        fields = ("status", "unit", "sample_count", "timestamps", "values", "source", "source_column",
                  "scope", "time_basis", "reason", "collection_status", "alert_observations")
        observations[f"metric:{name}"] = {
            "source": {"file": "input.json", "field": field},
            "measurement": {field: series[field] for field in fields if field in series},
        }
    return observations


def recorded_observations(source):
    window_fields = ("start_time", "end_time", "start_timestamp", "end_timestamp")
    observations = {
        "case:window": {"source": {"file": "input.json", "fields": list(window_fields)},
                        "value": {field: source[field] for field in window_fields if field in source}}
    }
    for field in ("alerts", "workload", "slow_queries", "workload_statistics"):
        value = source.get(field)
        observations[f"case:{field}"] = {
            "source": {"file": "input.json", "field": [field]},
            "status": "missing_data" if value is None else "recorded" if value else "empty",
            "value": value,
        }
    observed_database = json.loads(DATABASE["format_recorded_database_evidence"](source).splitlines()[1])
    for field in ("execution_plans", "existing_indexes"):
        observations[f"database:{field}"] = {
            "source": {"file": "input.json", "field": [field]},
            **observed_database[field],
        }
    if "context" in observed_database:
        observations["database:context"] = {
            "source": {"file": "input.json", "field": ["database_evidence_context"]},
            "value": observed_database["context"],
        }
    observations.update(recorded_metrics(source))
    return observations


def tool_observations(calls, findings):
    observations = {}
    seen = set()
    for line, role, text in expert_observations(calls, findings):
        summaries = json_block(text, EXPERT_HEADINGS, list, findings, "expert_metrics", line)
        if summaries is not None:
            result = {"metric_summaries": summaries}
        elif text.startswith("{"):
            try:
                result = json.loads(text)
            except ValueError:
                continue
            if not isinstance(result, dict) or not ({"metric", "status"} & result.keys()):
                continue
            result.pop("chart", None)
        else:
            continue
        key = json.dumps(result, sort_keys=True)
        if key in seen:
            continue
        seen.add(key)
        observations[f"tool:{len(observations) + 1}"] = {
            "source": {"file": "api_calls.jsonl", "line": line, "field": ["messages"]},
            "expert": role,
            "result": result,
        }
    return observations


def report_analysis(path):
    for number, line in enumerate(path.read_text(encoding="utf-8").splitlines(), 1):
        cells = line.split("|", 2)
        if len(cells) == 3 and not cells[0] and cells[1].strip() == "Root Cause":
            analysis = cells[2].strip().removesuffix("|").strip().removeprefix("Diagnosis Report:")
            if analysis.strip():
                return number, analysis.replace("<br>", "\n").strip()
    raise ValueError("The saved report has no root-cause analysis.")


def prepare_case(directory, row, review_id):
    findings = []
    if row.get("status") != "completed":
        raise ValueError("The saved diagnosis did not complete.")
    source, digest = saved_input(directory, row.get("evidence_sha256"), findings)
    if source is None:
        raise ValueError("The staged diagnosis input is unavailable.")
    if row.get("evidence_sha256") and digest != row["evidence_sha256"]:
        raise ValueError("The staged diagnosis input does not match the recorded hash.")
    if not isinstance(source.get("exceptions"), dict) or not isinstance(source.get("metric_series", {}), dict):
        raise ValueError("The staged metric records have an invalid format.")

    report_line, analysis = report_analysis(directory / "diagnosis.md")
    calls = list(model_messages(read_records(directory / "api_calls.jsonl", findings), findings))
    label_line, label = stage_call(calls, "label", findings)
    response = label.get("response")
    if not isinstance(response, str) or not response.strip():
        raise ValueError("The saved label response is unavailable.")
    labels, _ = PARSE_LABELS(response)
    if labels != row.get("predicted_labels"):
        raise ValueError("The saved prediction differs from the recorded label response.")

    observations = recorded_observations(source)
    observations.update(tool_observations(calls, findings))
    trace = audit_trace(directory, expected_input_sha256=digest)
    if trace["input_sha256"] != digest or trace["stage_response_lines"]["labels"] != label_line:
        raise ValueError("The saved input or trace changed during preparation.")
    observations["trace:coverage"] = {
        "source": {"file": "api_calls.jsonl", "stage_lines": trace["stage_response_lines"]},
        "metrics": trace["metrics"],
        "metric_delivery": trace["metric_delivery"],
        "database_evidence": trace["database_evidence"],
        "findings": trace["findings"],
    }
    return evidence_value({
        "review_id": review_id,
        "review_type": "root_causes" if labels else "abstention",
        "reported_labels": labels,
        "final_analysis": analysis,
        "analysis_source": {"file": "diagnosis.md", "line": report_line},
        "label_source": {"file": "api_calls.jsonl", "line": label_line, "field": ["response"]},
        "observations": observations,
    })


def prepare_run(directory):
    run = json.loads((directory / "run.json").read_text(encoding="utf-8"))
    if (not isinstance(run, dict) or run.get("kind") != "diagnosis"
            or not isinstance(run.get("run_id"), str) or not isinstance(run.get("items"), list)):
        raise ValueError("Expected a saved diagnosis run.")
    packets, index = [], {}
    for row in run["items"]:
        case_id = row.get("id") if isinstance(row, dict) else None
        if not valid_id(case_id):
            raise ValueError("The saved run contains an invalid case ID.")
        review_id = sha256(json.dumps([run.get("name"), run["run_id"], case_id]).encode("utf-8"))[:12]
        if review_id in index:
            raise ValueError("The saved run contains duplicate case IDs.")
        relative = Path("private") / case_id
        try:
            packet = prepare_case(directory / relative, row, review_id)
        except (OSError, ValueError) as error:
            packet = {"review_id": review_id, "review_type": "not_assessable", "reported_labels": [],
                      "final_analysis": None, "observations": {}}
            issue = str(error) if isinstance(error, ValueError) else "A required case file could not be read."
        else:
            issue = None
        packets.append(packet)
        index[review_id] = {"case_id": case_id, "directory": relative.as_posix(),
                            "review_type": packet["review_type"], "preparation_issue": issue}
    return sorted(packets, key=lambda packet: packet["review_id"]), index


def write_atomic(path, content):
    stream = NamedTemporaryFile(dir=path.parent, delete=False)
    staged = Path(stream.name)
    try:
        with stream:
            stream.write(content)
        staged.replace(path)
    finally:
        staged.unlink(missing_ok=True)


def publish_packets(directory, packets, index):
    output = (directory / "private" / "process_review").resolve()
    if not output.is_relative_to(directory.resolve()):
        raise ValueError("The review destination is outside the saved run.")
    output.mkdir(parents=True, exist_ok=True)
    content = (json.dumps(packets, indent=2, ensure_ascii=False) + "\n").encode("utf-8")
    manifest = {"rubric_version": RUBRIC_VERSION, "packets_sha256": sha256(content), "cases": index}
    write_atomic(output / "review_packets.json", content)
    write_atomic(output / "review_index.json",
                 (json.dumps(manifest, indent=2, ensure_ascii=False) + "\n").encode("utf-8"))
    return output


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--run-dir", type=Path, nargs="+", required=True, help="One or more saved diagnosis runs.")
    parser.add_argument("--write", action="store_true", help="Save the blinded packets and a local review index.")
    args = parser.parse_args()
    try:
        for directory in args.run_dir:
            packets, index = prepare_run(directory)
            counts = Counter(packet["review_type"] for packet in packets)
            print(f"{directory.name}: {len(packets)} cases, {counts['root_causes']} with labels, "
                  f"{counts['abstention']} abstentions, {counts['not_assessable']} not assessable")
            if args.write:
                print("Review input:", publish_packets(directory, packets, index))
    except (OSError, ValueError) as error:
        parser.exit(1, f"{error}\n")


if __name__ == "__main__":
    main()
