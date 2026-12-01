"""Check the evidence that reached each stage and assemble reference-free review packets."""

from ast import literal_eval
import hashlib
import json
import runpy

from common import DBPA_SCRIPTS, ROOT, SQL_FIELDS, completed_case, flow, relative, run_directory
from evaluate_offline import parse_labels, score_prediction
from five_case_baseline.analysis_report import load_jsonl


COMPARISON = runpy.run_path(str(DBPA_SCRIPTS / "06_compare_luna.py"))
DATABASE = runpy.run_path(str(ROOT / "third_party/DB-GPT/multiagents/tools/database_evidence.py"))
RECORDED = runpy.run_path(str(ROOT / "third_party/DB-GPT/prometheus_service_docker/metric_data.py"))
ROLE_METRICS = "## Recorded metrics for this case\n"
FINAL_METRICS = COMPARISON["REPORT_METRICS"]
DB_EVIDENCE = DATABASE["DATABASE_EVIDENCE_HEADING"] + "\n"
EXPERT_METRICS = "Recorded metric summaries: "


def messages(call):
    for message in call["messages"]:
        content = message.get("content") or ""
        if content.startswith("Observation: ["):
            items = literal_eval(content.removeprefix("Observation: "))
            yield from (item for item in items if isinstance(item, str))
        else:
            yield content


def payloads(texts, heading, starting_character):
    for text in texts:
        _, marker, section = text.partition(heading)
        if marker and section.startswith(starting_character):
            yield json.loads(section.splitlines()[0])


def last_task(calls, task):
    for number, entry in reversed(list(enumerate(calls, 1))):
        if entry["task"] == task:
            return number, entry
    raise ValueError("Missing recorded diagnostic stage: " + task)


def verified_metrics(summaries, source, case_id):
    result = {}
    for rows in summaries:
        for entry in rows:
            if entry.get("status", "available") != "available":
                continue
            metric = entry["metric"]
            series = RECORDED["lookup_recorded_metric"](source, metric)
            if series["status"] != "available":
                raise ValueError(f"{case_id} has an unrecorded available metric: {metric}")
            COMPARISON["verify_metric_summary"](case_id, entry, {metric: series["values"]})
            if entry["unit"] != series["unit"]:
                raise ValueError(f"{case_id} has a mismatched unit for {metric}.")
            result[metric] = {"status": "available", **entry}
    return result


def audit_completed(raw, status, case, plan):
    case_id = case["case_id"]
    source = flow.read_json(raw / "input.json")
    if source["alerts"] != []:
        raise ValueError("Unexpected alerts in " + case_id)
    calls = load_jsonl(raw / "api_calls.jsonl")
    if len(calls) != status["api_calls"] or any(call["model"] != status["model"] for call in calls):
        raise ValueError("Chat trace disagrees with the completed run: " + case_id)
    markers = (case_id, "source_label_name", "source_markers", "source_record_index", "archive_member",
               "reference_labels")
    if any(marker in text for call in calls for text in messages(call) for marker in markers):
        raise ValueError("Source metadata appeared in a model request: " + case_id)
    role_line, role = last_task(calls, "assign_role")
    reporter_line, reporter = last_task(calls, "refine_root_cause")
    label_line, label = last_task(calls, "label")
    role_readings = verified_metrics(payloads(messages(role), ROLE_METRICS, "["), source, case_id)
    final_readings = verified_metrics(payloads(messages(reporter), FINAL_METRICS, "["), source, case_id)
    observations = [(n, call) for n, call in enumerate(calls, 1) if call["role"].endswith("Expert")]
    expert_readings = verified_metrics(
        payloads((text for _, call in observations for text in messages(call)), EXPERT_METRICS, "["),
        source, case_id,
    )
    console = (raw / "console.log").read_text(encoding="utf-8", errors="replace")
    assigned = next((literal_eval(line.split(":", 1)[1].strip()) for line in console.splitlines()
                     if line.startswith("Assigned Experts:")), [])
    experts = {call["role"]: {"trace_line": n, "response": call["response"]} for n, call in observations
               if call["task"] == "expert_root_cause"}
    if not assigned or len(assigned) > 3 or len(set(assigned)) != len(assigned) or set(assigned) != set(experts):
        raise ValueError("Expert routing did not match the executed team: " + case_id)
    db_format = DATABASE["format_recorded_database_evidence"]
    expected_db = next(payloads((db_format(source),), DB_EVIDENCE, "{"))
    expert_db = {}
    for number, call in observations:
        for seen in payloads(messages(call), DB_EVIDENCE, "{"):
            if seen != expected_db:
                raise ValueError("Expert database evidence differs from the replay input: " + case_id)
            expert_db.setdefault(call["role"], number)
    final_db = list(payloads(messages(reporter), DB_EVIDENCE, "{"))
    if any(seen != expected_db for seen in final_db):
        raise ValueError("Reporter database evidence differs from the replay input: " + case_id)
    evidence = {}
    for name, entry in sorted((role_readings | expert_readings | final_readings).items()):
        evidence["metric:" + name] = entry
    for entry in payloads(messages(reporter), FINAL_METRICS, "["):
        for row in entry:
            if row["status"] != "available":
                evidence.setdefault("gap:" + row["metric"], row)
    if case.get("arm") == "full_evidence":
        if not all(name in source for name in SQL_FIELDS) or not final_db or not expert_db:
            raise ValueError("The full SQL evidence did not reach both the experts and reporter: " + case_id)
        for row in final_db[0]["execution_plans"]["entries"]:
            evidence["sql:" + row["plan"]["window"]] = row
        evidence["catalog:observed"] = final_db[0]["existing_indexes"]
    retrievals = load_jsonl(raw / "retrieval_calls.jsonl") if (raw / "retrieval_calls.jsonl").is_file() else []
    if any(row["threshold"] != plan["fixed_runtime"]["tool_distance_threshold"] for row in retrievals):
        raise ValueError("The retrieval threshold differs from the protocol: " + case_id)
    root = reporter["response"]
    if not isinstance(root, str) or not root.strip():
        raise ValueError("The final root-cause response is empty: " + case_id)
    labels = label["response"] if isinstance(label["response"], str) else ""
    try:
        parsed, duplicates = parse_labels(labels)
        valid = True
    except ValueError:
        parsed, duplicates, valid = [], 0, False
    review_id = hashlib.sha256(("process-review:" + case_id).encode()).hexdigest()[:12]
    row = {
        "case_id": case_id, "track": case["track"], "group": case["group"], "arm": case.get("arm"),
        "status": "completed", "model": status["model"], "input_sha256": status["input_sha256"],
        "raw_directory": relative(raw), "assigned_experts": assigned, "expert_drafts": experts,
        "role_request_line": role_line, "final_request_line": reporter_line, "label_response_line": label_line,
        "root_cause": root, "labels": labels, "parsed_labels": parsed, "valid_label_format": valid,
        "duplicate_labels": duplicates, "empty_model_responses": sum(not call["response"] for call in calls),
        "retrievals": len(retrievals), "retrievals_with_hits": sum(bool(item["results"]) for item in retrievals),
        "metrics_at_role_assignment": sorted(role_readings), "metrics_at_experts": sorted(expert_readings),
        "metrics_at_reporter": sorted(final_readings), "database_evidence_expert_first_lines": expert_db,
        "database_evidence_at_reporter": bool(final_db), "review_id": review_id,
    }
    reference = case["reference_labels"]
    if reference:
        vocabulary = flow.read_json(flow.DEFAULT_PROTOCOL)["label_vocabulary"]
        row["label_score"] = score_prediction(row, reference, vocabulary)
    row["normal_false_positive"] = bool(parsed) if reference == [] and valid else None
    packet = {"review_id": review_id, "reported_labels": parsed, "final_analysis": root, "observations": evidence}
    return row, packet


def audit_case(batch, case, plan):
    completed = completed_case(batch, case, plan)
    if completed is None:
        raise ValueError("No completed attempt for " + case["case_id"])
    raw, status = completed
    saved_report = run_directory(batch, case) / "diagnosis.md"
    if flow.digest(saved_report) != flow.digest(raw / "diagnosis.md"):
        raise ValueError("The report copy differs from the recorded report: " + case["case_id"])
    row, packet = audit_completed(raw, status, case, plan)
    row["report"] = relative(saved_report)
    return row, packet


def verify_smoke(batch, plan):
    expected_names = set(plan["historical_metrics"])
    for case_id in plan["smoke_order"]:
        row, _ = audit_case(batch, plan["cases"][case_id], plan)
        if row["track"] == "dbpa":
            stages = (row["metrics_at_role_assignment"], row["metrics_at_experts"], row["metrics_at_reporter"])
            if not all(expected_names.issubset(stage) for stage in stages):
                raise ValueError("Smoke evidence did not reach every expected stage for " + case_id)
    print(f"SMOKE VERIFIED: {len(plan['smoke_order'])} signed inputs and matching trace evidence.", flush=True)
