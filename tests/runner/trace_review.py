"""Review the saved trace for any recorded D-Bot diagnosis."""

import argparse
from ast import literal_eval
from collections import Counter
import hashlib
import json
import math
from pathlib import Path
import re
import runpy

from paths import SOURCE


DATABASE = runpy.run_path(str(SOURCE / "multiagents/tools/database_evidence.py"))
METRICS = runpy.run_path(str(SOURCE / "prometheus_service_docker/metric_data.py"))
ACTION = re.compile(r"^Action:[ \t]*([A-Za-z_]\w*)[ \t]*$", re.M)
DISPATCH = re.compile(r"^  Name: ([A-Za-z_]\w*)[ \t]*\n  Parameters: (.*)$", re.M)
UNLOGGED_ACTIONS = {"Speak", "obtain_start_and_end_time_of_anomaly"}
ROLE_HEADING = ("## Recorded metrics for this case\n",)
EXPERT_HEADINGS = ("Recorded metric summaries: ", "实测指标摘要: ")
REPORT_HEADINGS = ("## Metric tool observations\n", "## 指标工具观测\n")
DATABASE_HEADING = (DATABASE["DATABASE_EVIDENCE_HEADING"] + "\n",)
METRIC_TOOL = "whether_is_abnormal_metric"


def finding(findings, check, detail, *, mismatch=False, line=None):
    item = {"check": check, "status": "mismatch" if mismatch else "unavailable", "detail": detail}
    if line is not None:
        item["line"] = line
    if item not in findings:
        findings.append(item)


def read_records(path, findings):
    if not path.is_file():
        finding(findings, path.name, "The log was not saved.")
        return []
    try:
        lines = path.read_text(encoding="utf-8").splitlines()
    except (OSError, UnicodeError):
        finding(findings, path.name, "The log could not be read.")
        return []
    records = []
    for number, line in enumerate(lines, 1):
        if not line.strip():
            continue
        try:
            record = json.loads(line)
        except ValueError:
            record = None
        if isinstance(record, dict):
            records.append((number, record))
        else:
            finding(findings, path.name, "Expected a JSON object on this line.", line=number)
    return records


def saved_input(directory, expected_hash, findings):
    digest = None
    try:
        raw = (directory / "input.json").read_bytes()
        digest = hashlib.sha256(raw).hexdigest()
        source = json.loads(raw)
        if not isinstance(source, dict):
            raise ValueError("Expected a JSON object")
    except (OSError, ValueError):
        finding(findings, "case_input", "The saved input is missing or unreadable.")
        source = None
    if digest and expected_hash and digest != expected_hash:
        finding(findings, "case_input", "The saved input differs from its recorded hash.", mismatch=True)
    return source, digest


def stage_call(calls, task, findings):
    for line, call in reversed(calls):
        if call.get("task") == task:
            response = call.get("response")
            if not isinstance(response, str) or not response.strip():
                finding(findings, task, "The stage response is empty.", line=line)
            return line, call
    finding(findings, task, "The stage did not appear in the model trace.")
    return None, {}


def last_user_message(call):
    return next((message.get("content", "") for message in reversed(call.get("messages", []))
                 if message.get("role") == "user"), "") or ""


def model_messages(calls, findings):
    for line, call in calls:
        messages = call.get("messages")
        if (not isinstance(messages, list) or any(not isinstance(item, dict) for item in messages)
                or any(item.get("content") is not None and not isinstance(item["content"], str) for item in messages)):
            finding(findings, "api_calls.jsonl", "The request messages could not be inspected.", line=line)
            yield line, dict(call, messages=[])
        else:
            yield line, call


def expert_observations(calls, findings):
    seen = set()
    for line, call in calls:
        role = call.get("role")
        if not isinstance(role, str) or not role.endswith("Expert"):
            continue
        for message in call["messages"]:
            text = message.get("content") or ""
            if message.get("role") != "assistant" or not text.startswith("Observation: "):
                continue
            key = role, text
            if key in seen:
                continue
            seen.add(key)
            payload = text.removeprefix("Observation: ")
            if payload.startswith("["):
                try:
                    parts = literal_eval(payload)
                except (ValueError, SyntaxError):
                    finding(findings, "expert_observations", "The grouped tool response could not be decoded.",
                            line=line)
                    continue
                if isinstance(parts, (list, tuple)):
                    yield from ((line, role, part) for part in parts if isinstance(part, str))
            else:
                yield line, role, payload


def json_block(text, headings, expected_type, findings, check, line):
    for heading in headings:
        _, marker, section = text.rpartition(heading)
        if not marker:
            continue
        try:
            value = json.loads(section.split("\n", 1)[0])
        except ValueError:
            value = None
        if isinstance(value, expected_type):
            return value
        finding(findings, check, "The evidence block could not be decoded.", line=line)
        break
    return None


def numeric_match(value, expected):
    return type(value) in (int, float) and math.isclose(value, expected, rel_tol=1e-12, abs_tol=0.000050001)


def metric_matches(observation, source):
    name = observation.get("storage_key") or observation["metric"]
    if not isinstance(name, str):
        return False
    try:
        series = METRICS["lookup_recorded_metric"](source, name)
        if series["status"] != "available":
            return False
        values = series["values"]
        expected = {"sample_count": len(values), "minimum": min(values),
                    "maximum": max(values), "mean": math.fsum(values) / len(values)}
        return (observation.get("unit") == series["unit"]
                and all(numeric_match(observation.get(key), value) for key, value in expected.items()))
    except (AttributeError, KeyError, TypeError, ValueError, OverflowError):
        return False


def review_metrics(blocks, source, stage, findings):
    metrics = {}
    count = 0
    for line, observations in blocks:
        for observation in observations:
            if not isinstance(observation, dict):
                finding(findings, stage, "A metric observation was not a JSON object.", line=line)
                continue
            name = observation.get("metric")
            status = observation.get("status", "available")
            if not isinstance(status, str) or (name is not None and not isinstance(name, str)):
                finding(findings, stage, "A metric observation had an invalid name or status.", line=line)
                continue
            count += 1
            if name is None:
                continue
            metric = metrics.setdefault(name, {"first_request_line": line, "statuses": [],
                                               "measurements_checked": 0})
            if status not in metric["statuses"]:
                metric["statuses"].append(status)
            if source is None or status not in {"available", "normal", "abnormal"}:
                continue
            metric["measurements_checked"] += 1
            if not metric_matches(observation, source):
                finding(findings, stage, f"The measured summary for {name} differs from the saved input.",
                        mismatch=True, line=line)
    return {"observations": count, "metrics": metrics}


def review_metric_delivery(blocks, reporter, findings):
    def recorded(entry):
        if isinstance(entry, dict) and "metric" in entry:
            return json.dumps({key: value for key, value in entry.items() if key != "chart"}, sort_keys=True)

    expert_records = {value for _, rows in blocks for entry in rows if (value := recorded(entry)) is not None}
    visible = (None if reporter is None else
               {value for entry in reporter if (value := recorded(entry)) is not None})
    missing = None if visible is None else sorted(
        {str(json.loads(entry)["metric"]) for entry in expert_records - visible})
    if missing:
        finding(findings, "metric_delivery", "Some logged expert observations are missing from the reporter request.",
                mismatch=True)
    return {"expert_records": len(expert_records), "reporter_records": None if visible is None else len(visible),
            "missing_metrics": missing}


def review_experts(calls, console, findings):
    assigned = None
    for line in console.splitlines():
        if not line.startswith("Assigned Experts:"):
            continue
        try:
            names = literal_eval(line.split(":", 1)[1].strip())
        except (ValueError, SyntaxError):
            break
        if isinstance(names, list) and all(isinstance(name, str) for name in names):
            assigned = names
        break
    executed = sorted({call["role"] for _, call in calls
                       if call.get("task") == "expert_root_cause" and isinstance(call.get("role"), str)})
    if assigned is None or not executed:
        finding(findings, "expert_routing", "Assigned experts and completed expert responses could not both be read.")
    elif len(set(assigned)) != len(assigned) or set(assigned) != set(executed):
        finding(findings, "expert_routing", "The assigned experts differ from the experts that returned analyses.",
                mismatch=True)
    return {"assigned": assigned, "responded": executed}


def review_dispatches(calls, console, findings):
    requests = []
    action_replies = 0
    for line, call in calls:
        if call.get("task") != "mcts_action":
            continue
        action_replies += 1
        response = call.get("response")
        if not isinstance(response, str):
            continue
        action = ACTION.search(response)
        if action and action[1] not in UNLOGGED_ACTIONS:
            requests.append((line, action[1], response))
    dispatches = DISPATCH.findall(console)
    metric_routes = []
    paired = bool(requests) and [name for _, name, _ in requests] == [name for name, _ in dispatches]
    if not paired:
        finding(findings, "tool_dispatch", "The action replies and dispatch log could not be paired in order.")
    else:
        for (line, name, response), (_, parameters) in zip(requests, dispatches):
            if name != METRIC_TOOL:
                continue
            try:
                requested = json.loads(response.split("Action Input:", 1)[1])
                dispatched = literal_eval(parameters)
            except (ValueError, SyntaxError, IndexError):
                requested, dispatched = None, None
            if not isinstance(requested, dict) or not isinstance(dispatched, dict):
                finding(findings, "metric_dispatch", "The metric arguments could not be compared.", line=line)
                continue
            if "metric_name" in requested:
                match = requested["metric_name"] == dispatched.get("metric_name")
                metric_routes.append({"action_line": line, "requested": requested["metric_name"],
                                      "dispatched": dispatched.get("metric_name"), "match": match})
                if not match:
                    finding(findings, "metric_dispatch", "The tool received a different metric from the one requested.",
                            mismatch=True, line=line)
    return {"action_replies": action_replies, "requested": dict(Counter(name for _, name, _ in requests)),
            "logged_dispatches": dict(Counter(name for name, _ in dispatches)), "paired_in_order": paired,
            "metric_routes": metric_routes}


def review_database(observer, reporter, reporter_line, source, findings):
    blocks = []
    for line, expert, text in observer:
        block = json_block(text, DATABASE_HEADING, dict, findings, "database_evidence", line)
        if block is not None:
            blocks.append((line, expert, block))
    final = json_block(reporter, DATABASE_HEADING, dict, findings, "database_evidence", reporter_line)
    if final is not None:
        blocks.append((reporter_line, "reporter", final))
    fields = ("execution_plans", "existing_indexes")
    if source is not None:
        expected = json.loads(DATABASE["format_recorded_database_evidence"](source).splitlines()[1])
        if any(expected[key]["status"] == "available" for key in fields) and (
                final is None or not any(stage != "reporter" for _, stage, _ in blocks)):
            finding(findings, "database_evidence", "Recorded database evidence was not visible at both stages.")
        for line, _, block in blocks:
            if block != expected:
                finding(findings, "database_evidence", "The SQL plans or index inventory differ from the saved input.",
                        mismatch=True, line=line)
    visible = {}
    for line, stage, block in blocks:
        visible.setdefault(stage, {
            "first_request_line": line,
            **{name: {"status": value.get("status"),
                      "entries": len(value["entries"]) if isinstance(value.get("entries"), list) else None}
               for name in fields if isinstance((value := block.get(name)), dict)},
        })
    return visible


def audit_trace(directory, *, expected_input_sha256=None, expected_model=None):
    findings = []
    source, digest = saved_input(directory, expected_input_sha256, findings)
    calls = list(model_messages(read_records(directory / "api_calls.jsonl", findings), findings))
    retrievals = read_records(directory / "retrieval_calls.jsonl", findings)
    try:
        console = (directory / "console.log").read_text(encoding="utf-8")
    except (OSError, UnicodeError):
        console = ""
        finding(findings, "console.log", "The dispatch log is missing or unreadable.")
    models = sorted({call["model"] for _, call in calls if isinstance(call.get("model"), str)})
    if expected_model:
        if models and models != [expected_model]:
            finding(findings, "model", "The logged model differs from the requested model.", mismatch=True)
        if not models or any(not isinstance(call.get("model"), str) for _, call in calls):
            finding(findings, "model", "Some model identities could not be verified.")
    role_line, role = stage_call(calls, "assign_role", findings)
    report_line, report = stage_call(calls, "refine_root_cause", findings)
    label_line, _ = stage_call(calls, "label", findings)
    role_text = last_user_message(role)
    report_text = re.split(r"\n## (?:Expert findings|专家分析)\n", last_user_message(report), maxsplit=1)[0]
    observations = list(expert_observations(calls, findings))
    role_metrics = json_block(role_text, ROLE_HEADING, list, findings, "role_metrics", role_line)
    report_metrics = json_block(report_text, REPORT_HEADINGS, list, findings, "report_metrics", report_line)
    if role_line is not None and role_metrics is None:
        finding(findings, "role_metrics", "The role assignment has no structured metric summary.", line=role_line)
    if report_line is not None and report_metrics is None:
        finding(findings, "report_metrics", "The final report request has no structured metric observations.",
                line=report_line)
    expert_metrics = []
    for line, _, observation in observations:
        block = json_block(observation, EXPERT_HEADINGS, list, findings, "expert_metrics", line)
        if block is None and observation.startswith("{"):
            try:
                entry = json.loads(observation)
            except ValueError:
                entry = None
            block = [entry] if isinstance(entry, dict) and "metric" in entry else None
        if block:
            expert_metrics.append((line, block))
    stages = {
        "role_assignment": review_metrics([(role_line, role_metrics or [])], source, "role_metrics", findings),
        "experts": review_metrics(expert_metrics, source, "expert_metrics", findings),
        "reporter": review_metrics([(report_line, report_metrics or [])], source, "report_metrics", findings),
    }
    experts = review_experts(calls, console, findings)
    tools = review_dispatches(calls, console, findings)
    database = review_database(observations, report_text, report_line, source, findings)
    delivery = review_metric_delivery(expert_metrics, report_metrics, findings)
    status = "mismatch" if any(item["status"] == "mismatch" for item in findings) else (
        "incomplete" if findings else "verified")
    return {
        "schema_version": 1, "status": status, "input_sha256": digest,
        "expected_input_sha256": expected_input_sha256, "expected_model": expected_model,
        "models": models, "model_responses": len(calls),
        "stage_response_lines": {"role_assignment": role_line, "reporter": report_line, "labels": label_line},
        "experts": experts, "tools": tools, "metrics": stages, "metric_delivery": delivery,
        "database_evidence": database,
        "retrievals": {"log_complete": all(item["check"] != "retrieval_calls.jsonl" for item in findings),
                       "recorded_queries": len(retrievals),
                       "with_hits": sum(bool(item.get("results")) for _, item in retrievals)},
        "findings": findings,
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--case-dir", type=Path, required=True, help="Directory containing a saved diagnosis trace.")
    parser.add_argument("--input-sha256", help="Expected SHA-256 of the saved input, if available.")
    parser.add_argument("--model", help="Expected diagnosis model, if available.")
    args = parser.parse_args()
    if not args.case_dir.is_dir():
        parser.error("The case directory must exist.")
    review = audit_trace(args.case_dir, expected_input_sha256=args.input_sha256, expected_model=args.model)
    print(json.dumps(review, indent=2, ensure_ascii=True))
    return {"verified": 0, "mismatch": 1, "incomplete": 2}[review["status"]]


if __name__ == "__main__":
    raise SystemExit(main())
