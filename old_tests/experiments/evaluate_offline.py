"""Score saved predictions against a frozen protocol without model calls."""

import argparse
import ast
from collections import Counter
import hashlib
import json
from pathlib import Path
import re


ROOT = Path(__file__).resolve().parents[1]
DEFAULT_PROTOCOL = ROOT / "experiments/evaluation_protocol.json"


def normalize_label(label):
    return re.sub(r"\s+", " ", label.replace("_", " ").strip()).casefold()


def parse_labels(value):
    if isinstance(value, str):
        if value.strip() in {"None", "null"}:
            value = None
        else:
            try:
                value = json.loads(value)
            except (ValueError, TypeError):
                try:
                    value = ast.literal_eval(value)
                except (ValueError, SyntaxError, TypeError):
                    raise ValueError("Expected an array of labels or None/null.") from None
    if value is None:
        return [], 0
    if not isinstance(value, list) or any(not isinstance(x, str) or not x.strip() for x in value):
        raise ValueError("Every label must be a nonempty string in a list.")
    labels = [normalize_label(item) for item in value]
    return sorted(set(labels)), len(labels) - len(set(labels))


def score_prediction(record, reference, vocabulary):
    truth = {normalize_label(label) for label in reference}
    if not truth:
        raise ValueError("This anomaly-only protocol requires nonempty reference labels.")
    parsed, duplicates, error = [], 0, None
    try:
        if "labels" not in record:
            raise ValueError("Missing labels field.")
        parsed, duplicates = parse_labels(record["labels"])
    except ValueError as exc:
        error = str(exc)
    completed = record.get("status") == "completed"
    has_analysis = isinstance(record.get("root_cause"), str) and bool(record["root_cause"].strip())
    scoreable = completed and has_analysis and error is None
    predicted = set(parsed) if scoreable else set()
    tp, fp, fn = len(truth & predicted), len(predicted - truth), len(truth - predicted)
    precision = tp / (tp + fp) if tp + fp else 0.0
    recall = tp / (tp + fn)
    f1 = 2 * tp / (2 * tp + fp + fn)
    known = {normalize_label(label) for label in vocabulary}
    return {
        "case_id": record["case_id"], "status": record.get("status", "missing"),
        "run_completed": completed, "has_root_cause": has_analysis,
        "label_format_valid": error is None, "format_error": error,
        "scoreable": scoreable, "reference_labels": sorted(truth),
        "parsed_labels": parsed, "scored_labels": sorted(predicted),
        "unknown_labels": sorted(set(parsed) - known), "duplicate_labels": duplicates,
        "matched_labels": sorted(truth & predicted),
        "extra_labels": sorted(predicted - truth), "missed_labels": sorted(truth - predicted),
        "tp": tp, "fp": fp, "fn": fn, "precision": precision,
        "recall": recall, "f1": f1, "exact_match": bool(scoreable and predicted == truth),
        "evidence_support": "not_automatically_scored",
    }


def expected_input_sha256(case):
    return case.get("input_sha256", case["source_sha256"])


def evaluate_records(records, protocol):
    references = {case["case_id"]: case["reference_labels"] for case in protocol["cases"]}
    input_hashes = {case["case_id"]: expected_input_sha256(case) for case in protocol["cases"]}
    conditions = protocol["pilot_design"]["conditions"]
    repeats = protocol["pilot_design"]["replicates_per_case"]
    expected = {(condition, case_id, repeat) for condition in conditions
                for case_id in references for repeat in range(1, repeats + 1)}
    supplied = {}
    for record in records:
        if not isinstance(record, dict) or type(record.get("replicate")) is not int:
            raise ValueError("Each run needs an object with an integer replicate number.")
        key = (record.get("condition"), record.get("case_id"), record.get("replicate"))
        if key not in expected:
            raise ValueError("Unexpected case, condition, or replicate: " + repr(key))
        if key in supplied:
            raise ValueError("Duplicate planned run: " + repr(key))
        if record.get("status") == "completed" and record.get("input_sha256") != input_hashes[key[1]]:
            raise ValueError("Completed run does not match the frozen input: " + key[1])
        supplied[key] = record
    rows = []
    for condition, case_id, repeat in sorted(expected):
        record = supplied.get((condition, case_id, repeat), {
            "case_id": case_id, "status": "not_run", "labels": [], "root_cause": ""})
        row = score_prediction(record, references[case_id], protocol["label_vocabulary"])
        row.update(condition=condition, replicate=repeat)
        rows.append(row)
    summaries = {}
    for condition in conditions:
        subset = [row for row in rows if row["condition"] == condition]
        n = len(subset)
        tp, fp, fn = (sum(row[key] for row in subset) for key in ["tp", "fp", "fn"])
        summaries[condition] = {
            "planned_runs": n, "supplied_runs": sum(row["status"] != "not_run" for row in subset),
            "statuses": dict(Counter(row["status"] for row in subset)),
            "completion_rate": sum(row["run_completed"] for row in subset) / n,
            "scoreable_rate": sum(row["scoreable"] for row in subset) / n,
            "exact_set_accuracy": sum(row["exact_match"] for row in subset) / n,
            "macro_case_f1": sum(row["f1"] for row in subset) / n,
            "micro_precision": tp / (tp + fp) if tp + fp else 0.0,
            "micro_recall": tp / (tp + fn),
            "micro_f1": 2 * tp / (2 * tp + fp + fn),
            "tp": tp, "fp": fp, "fn": fn,
        }
    return {"protocol_id": protocol["protocol_id"], "summaries": summaries, "runs": rows,
            "interpretation": "Development-set agreement; not independent accuracy or causal proof."}


def verify_protocol_inputs(protocol):
    from prepare_runtime import DIAGNOSTIC_INPUT_MODE, diagnostic_input_bytes

    evidence_only = protocol.get("input_policy", {}).get("runtime_input_mode") == DIAGNOSTIC_INPUT_MODE
    for case in protocol["cases"]:
        path = ROOT / case["source_path"]
        source_bytes = path.read_bytes()
        if hashlib.sha256(source_bytes).hexdigest() != case["source_sha256"]:
            raise ValueError("Frozen case changed: " + case["case_id"])
        data = json.loads(source_bytes)
        if data["labels"] != case["reference_labels"]:
            raise ValueError("Frozen reference changed: " + case["case_id"])
        if evidence_only or "input_sha256" in case:
            actual = hashlib.sha256(diagnostic_input_bytes(data)).hexdigest()
            if actual != case.get("input_sha256"):
                raise ValueError("Frozen diagnostic input changed: " + case["case_id"])


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--predictions", type=Path, required=True)
    parser.add_argument("--protocol", type=Path, default=DEFAULT_PROTOCOL)
    parser.add_argument("--output", type=Path, required=True)
    options = parser.parse_args()
    if options.output.exists():
        parser.error("Choose a new output path; existing results are never overwritten.")
    protocol = json.loads(options.protocol.read_text(encoding="utf-8"))
    verify_protocol_inputs(protocol)
    records = json.loads(options.predictions.read_text(encoding="utf-8"))
    if not isinstance(records, list):
        parser.error("Predictions must be a JSON array of planned run records.")
    report = evaluate_records(records, protocol)
    report["protocol_sha256"] = hashlib.sha256(options.protocol.read_bytes()).hexdigest()
    report["predictions_sha256"] = hashlib.sha256(options.predictions.read_bytes()).hexdigest()
    options.output.parent.mkdir(parents=True, exist_ok=True)
    options.output.write_text(json.dumps(report, indent=2) + "\n", encoding="utf-8")
    print(json.dumps(report["summaries"], indent=2))


if __name__ == "__main__":
    main()
