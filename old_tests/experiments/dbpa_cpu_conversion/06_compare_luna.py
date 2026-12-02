"""Compare the saved DBPA runs at the model-request and retrieval boundaries."""

import argparse
from ast import literal_eval
from collections import Counter
import json
import math
from pathlib import Path
import re
import runpy
from statistics import mean
from typing import Union

from dbpa import batch_path, sha256, write_json
from evaluate_offline import parse_labels
from five_case_baseline.analysis_report import load_jsonl
from five_case_baseline import workflow as flow
from offline_audit.audit_cases_offline import SOURCE, native_function
from run_case import root_cause_text


RECORDED_SUMMARY = "Observation: Recorded metric summaries: "
METRIC_TOOL = "Observation: "
KNOWLEDGE_HEADING = "General diagnostic knowledge for the recorded metrics:"
REPORT_METRICS = "## Metric tool observations\n"
METRIC_CHECK = "whether_is_abnormal_metric"


def reply(calls, task):
    (call,) = ({"line": index, "response": row["response"]} for index, row in enumerate(calls, 1)
               if row["task"] == task)
    return call


def model_observations(calls):
    recorded = {}
    direct = {}
    knowledge_messages = set()
    for line_number, call in enumerate(calls, 1):
        for message in call["messages"]:
            content = message.get("content") or ""
            if content.startswith(RECORDED_SUMMARY):
                first_line, _, _ = content.partition("\n")
                for entry in json.loads(first_line.removeprefix(RECORDED_SUMMARY)):
                    key = entry["metric"]
                    if key in recorded and recorded[key]["value"] != entry:
                        raise ValueError("The model received conflicting summaries for " + key)
                    recorded.setdefault(key, {"first_request_line": line_number, "value": entry})
                if KNOWLEDGE_HEADING in content:
                    knowledge_messages.add(content)
            elif content.startswith(METRIC_TOOL + '{"metric": '):
                value = json.loads(content.removeprefix(METRIC_TOOL))
                direct.setdefault(value["metric"], {"first_request_line": line_number, "value": value})
    return recorded, direct, len(knowledge_messages)


def observation_after_action(calls, response_line, response):
    for number, call in enumerate(calls[response_line:], response_line + 1):
        for action, observation in zip(call["messages"], call["messages"][1:]):
            content = observation.get("content") or ""
            if action.get("content") == response and content.startswith(METRIC_TOOL + '{"metric": '):
                return number, json.loads(content.removeprefix(METRIC_TOOL))
    return None, None


def metric_routes(calls, console, parse_action):
    actions = []
    for line, call in enumerate(calls, 1):
        response = call["response"] or ""
        if call["task"] != "mcts_action" or not isinstance(response, str) or METRIC_CHECK not in response:
            continue
        action = parse_action(None, {"content": response})
        if getattr(action, "tool", None) == METRIC_CHECK:
            actions.append((line, call["role"], response, json.loads(action.tool_input)))

    dispatches = list(re.finditer(
        rf"^  Name: {METRIC_CHECK}[ \t]*\n  Parameters: ([^\n]*)", console, re.M,
    ))
    if len(actions) != len(dispatches):
        raise ValueError("Metric action count differs between model responses and tool dispatches.")
    routes = []
    for (line, role, response, arguments), dispatch in zip(actions, dispatches):
        sent = literal_eval(dispatch[1])
        observed_line, observation = observation_after_action(calls, line, response)
        if observation and observation["metric"] != sent["metric_name"]:
            raise ValueError("The model observation disagrees with the corresponding tool dispatch.")
        requested = arguments.get("metric_name")
        routes.append({
            "action_response_line": line, "role": role, "requested_metric": requested,
            "dispatched_metric": sent["metric_name"],
            "console_dispatch_line": console.count("\n", 0, dispatch.start()) + 1,
            "observation_request_line": observed_line, "observation": observation,
            "request_matches_dispatch": None if requested is None else requested == sent["metric_name"],
        })
    return routes


def verify_metric_summary(case_id, summary, source_series):
    name = summary["metric"]
    values = source_series[name]
    if ((summary["sample_count"], summary["minimum"], summary["maximum"]) !=
            (len(values), min(values), max(values))
            or not math.isclose(summary["mean"], mean(values), rel_tol=0, abs_tol=0.000050001)):
        raise ValueError(f"{case_id} observation differs from the source for {name}.")


def collect_run(output, case, runtime, completed_case, parse_action, *, require_resolved_window=True):
    case_id = case["case_id"]
    directory = output / "cases" / case_id
    completed = completed_case(directory, case, runtime)
    if completed is None:
        raise ValueError(f"{output.name} has no completed diagnosis for {case_id}.")
    run, status = completed
    source = flow.read_json(run / "input.json")
    if source["alerts"] != []:
        raise ValueError("The staged evidence contains alerts for " + case_id)
    api_path = run / "api_calls.jsonl"
    calls = load_jsonl(api_path)
    expected_model = runtime["fixed_runtime"]["model"]
    if len(calls) != status["api_calls"] or any(call["model"] != expected_model for call in calls):
        raise ValueError("The live trace differs from the completed status for " + case_id)

    recorded, direct, visible_knowledge = model_observations(calls)
    source_series = {key: value["values"] for key, value in source["metric_series"].items()} | source["exceptions"]["cpu"]
    for entry in recorded.values():
        verify_metric_summary(case_id, entry["value"], source_series)
    measured = {name for name, entry in direct.items() if entry["value"].get("sample_count", 0) > 0} | recorded.keys()
    actions = [call for call in calls if call["task"] == "mcts_action"]
    bounds = f"start_time is {source['start_time']} and end_time is {source['end_time']}."
    prompts = ["\n".join(message.get("content") or "" for message in call["messages"]) for call in actions]
    bound_prompts = sum(bounds in prompt for prompt in prompts)
    has_placeholders = any(re.search(r"\$\{(?:start_time|end_time)\}", prompt) for prompt in prompts)
    if require_resolved_window and (not actions or bound_prompts != len(actions) or has_placeholders):
        raise ValueError("Some expert prompts lack the resolved case window for " + case_id)

    searches = load_jsonl(run / "retrieval_calls.jsonl")
    if any(search["threshold"] != runtime["fixed_runtime"]["tool_distance_threshold"] for search in searches):
        raise ValueError("A retrieval used an unexpected threshold for " + case_id)
    console = (run / "console.log").read_text(encoding="utf-8", errors="replace")
    routes = metric_routes(calls, console, parse_action)
    for route in routes:
        observation = route["observation"]
        if observation and observation["metric"] == "cpu_usage" and observation.get("sample_count", 0) > 0:
            verify_metric_summary(case_id, observation, source_series)
    dispatches = re.findall(r"^  Name: (\w+)[ \t]*\n  Parameters: ([^\n]*)", console, re.M)
    matching_dispatches = [parameters for name, parameters in dispatches if name == "match_diagnose_knowledge"]
    labels = reply(calls, "label")
    refined = reply(calls, "refine_root_cause")
    report_metrics = []
    for message in calls[refined["line"] - 1]["messages"]:
        _, heading, content = (message.get("content") or "").partition(REPORT_METRICS)
        if heading:
            report_metrics.extend(json.loads(content.splitlines()[0]))
    for summary in report_metrics:
        if summary.get("sample_count", 0) > 0 and summary["metric"] in source_series:
            verify_metric_summary(case_id, summary, source_series)
    report = directory / "diagnosis.md"
    if sha256(report) != sha256(run / "diagnosis.md"):
        raise ValueError("The saved diagnosis copy differs from the original for " + case_id)
    final_analysis = root_cause_text(report.read_text(encoding="utf-8"))
    if not final_analysis:
        raise ValueError("The saved diagnosis contains no root-cause analysis for " + case_id)
    reference_markers = (case_id, case["source_label_name"], "source_markers")
    if any(marker in (message.get("content") or "") for call in calls for message in call["messages"]
           for marker in reference_markers):
        raise ValueError("Source reference metadata appeared in a model request for " + case_id)
    return {
        "run_id": status["run_id"], "raw_directory": status["artifacts_directory"], "api_log_sha256": sha256(api_path),
        "input_sha256": status["input_sha256"], "recorded_alert_count": len(source["alerts"]),
        "public_report": report.relative_to(output).as_posix(), "measured_metrics_seen": sorted(measured),
        "recorded_metric_summaries": recorded, "direct_metric_observations": direct, "metric_routes": routes,
        "expert_window": bounds if bound_prompts else "Unresolved",
        "expert_action_requests": len(actions), "requests_with_resolved_window": bound_prompts,
        "role_assignment": reply(calls, "assign_role"),
        "knowledge_dispatches": len(matching_dispatches), "empty_knowledge_dispatches": matching_dispatches.count("[]"),
        "retrieval_queries": len(searches), "retrievals_with_hits": sum(bool(query["results"]) for query in searches),
        "retrieval_results": searches, "distinct_knowledge_messages_seen": visible_knowledge,
        "label_response": labels, "normalized_labels": parse_labels(labels["response"]),
        "refined_root_cause": refined, "final_report_metric_observations": report_metrics, "saved_root_cause": final_analysis,
        "model_task_counts": dict(Counter(call["task"] for call in calls)),
        "diagnosis_tokens": status["total_tokens"], "elapsed_seconds": status["elapsed_seconds"],
        "action_parse_retries": len(re.findall(r"^.*Fail to parse the response, retrying \.\.\.", console, re.M)),
    }


def compare(batch_name, after_name, before_name="luna-01"):
    runner = runpy.run_path(str(Path(__file__).with_name("05_run_luna.py")))
    batch = (batch_path(batch_name) / "05_luna_runs").resolve()
    before = (batch / before_name).resolve()
    after = (batch / after_name).resolve()
    if before.parent != batch or after.parent != batch or after == before:
        raise ValueError("Choose two different completed runs in the selected batch.")
    prior_results = flow.read_json(before / "comparison.json")
    baseline = flow.read_json(before / "protocol.json")
    current = flow.read_json(after / "protocol.json")
    previous_protocol = prior_results.get("after_protocol_sha256", prior_results.get("protocol_sha256"))
    if previous_protocol != sha256(before / "protocol.json"):
        raise ValueError("The baseline results do not match their protocol.")
    fields = ("conversion_summary_sha256", "cases", "fixed_runtime", "run_order", "ada_build_sha256")
    if any(baseline[key] != current[key] for key in fields):
        raise ValueError("The two runs must use the same inputs and recorded runtime settings.")

    namespace = runpy.run_path(str(SOURCE / "multiagents/utils/utils.py"))
    namespace.update(Union=Union, re=re, json=json, OutputParserError=ValueError,
                     combine_similar_answers=lambda text, **kwargs: text)
    parse_action = native_function("multiagents/agent_conf/output_parser.py", "parse", namespace, owner="DBDiag")
    previous = {row["case_id"]: row for row in prior_results["runs"]}
    rows = []
    for case_id in current["run_order"]:
        case = current["cases"][case_id]
        baseline_run = collect_run(before, case, baseline, runner["completed_case"], parse_action,
                                   require_resolved_window="after_protocol_sha256" in prior_results)
        current_run = collect_run(after, case, current, runner["completed_case"], parse_action)
        saved_baseline = previous[case_id].get("after", previous[case_id])
        expected_log = saved_baseline.get("api_log_sha256", saved_baseline.get("raw_api_log_sha256"))
        if baseline_run["api_log_sha256"] != expected_log or baseline_run["run_id"] != saved_baseline["run_id"]:
            raise ValueError("The baseline trace differs from its comparison record for " + case_id)
        if baseline_run["input_sha256"] != current_run["input_sha256"]:
            raise ValueError("The traces used different input files for " + case_id)
        rows.append({
            "case_id": case_id, "reference_dbpa_category": case["source_label_name"],
            "input_sha256": current_run["input_sha256"], "recorded_alert_count": current_run["recorded_alert_count"],
            "before": baseline_run, "after": current_run,
        })
    write_json(after / "comparison.json", {
        "before_run": before.name, "after_run": after.name, "same_input_and_settings_verified": True,
        "before_protocol_sha256": sha256(before / "protocol.json"), "after_protocol_sha256": sha256(after / "protocol.json"),
        "before_comparison_sha256": sha256(before / "comparison.json"), "runs": rows,
    })
    for row in rows:
        print(row["case_id"], "measured metrics", len(row["before"]["measured_metrics_seen"]),
              "->", len(row["after"]["measured_metrics_seen"]), "retrievals",
              row["before"]["retrieval_queries"], "->", row["after"]["retrieval_queries"],
              "label", repr(row["before"]["label_response"]["response"]), "->", repr(row["after"]["label_response"]["response"]))


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--batch-name", required=True)
    parser.add_argument("--before", default="luna-01")
    parser.add_argument("--after", default="luna-02")
    args = parser.parse_args()
    compare(args.batch_name, args.after, args.before)
