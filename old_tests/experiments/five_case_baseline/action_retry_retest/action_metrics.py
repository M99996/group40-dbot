"""Measure action requests and tool activity from saved diagnosis logs."""

import re

from analysis_report import load_jsonl, prefix_matches
import workflow as flow


MAX_ATTEMPTS = 3
FORMAT_START = "Choose your next diagnostic step."
RETRY = re.compile(r"^Attempt (\d+)/(\d+): the previous reply ([^\n]+)\n")
RETRY_LOG = re.compile(r"^(?:\[[^\]\r\n]+\] )?Fail to parse the response, retrying \.\.\.", re.M)
STOP_LOG = re.compile(r"^\[[^\]\r\n]+\] Action step failed after (\d+) attempts:", re.M)
DISPATCH_LOG = re.compile(r"^  Name: [A-Za-z_]\w*[ \t]*\r?\n  Parameters:", re.M)

METRIC_LABELS = {
    "mcts_actions": "Action responses",
    "empty_actions": "Empty action responses",
    "prefix_failures": "Legacy prefix-check failures",
    "console_parse_retries": "Logged parse retries",
    "identical_action_requests": "Consecutive identical action requests",
    "logged_tool_dispatches": "Logged tool dispatches",
    "nonempty_retrievals": "Retrievals with hits",
    "ended_action_steps": "Action steps stopped after their retry budget",
    "diagnosis_responses": "Diagnosis responses",
    "diagnosis_tokens": "Diagnosis tokens",
    "elapsed_seconds": "Elapsed seconds",
}


def action_trace(calls, verify_repair):
    """Check actual retry request order and guidance, preserving message contents in private logs."""
    actions = 0
    repeated = 0
    previous_request = None
    previous_attempt = None
    previous_empty = False
    attempts = []
    issues = []
    for number, call in enumerate(calls, 1):
        if call.get("task") != "mcts_action":
            previous_request = previous_attempt = None
            previous_empty = False
            continue
        actions += 1
        messages = call["messages"]
        request = (call["role"], call["request_parameters"], messages)
        repeated += request == previous_request
        previous_request = request
        if not verify_repair:
            continue

        last = messages[-1] if messages else {}
        text = last.get("content") or ""
        correction = RETRY.match(text)
        attempt, limit = (map(int, correction.group(1, 2)) if correction else (1, MAX_ATTEMPTS))
        prompt = text[correction.end():] if correction else text
        context = (call["role"], call["request_parameters"], messages[:-1])
        if last.get("role") != "user" or not prompt.startswith(FORMAT_START):
            issues.append(f"Action record {number} lacks the repaired action reminder.")
        elif correction and (
            limit != MAX_ATTEMPTS or not 2 <= attempt <= MAX_ATTEMPTS
            or previous_attempt != (attempt - 1, context)
        ):
            issues.append(f"Action record {number} has an invalid retry order, budget, or request context.")
        elif correction and previous_empty and correction[3] != "was empty.":
            issues.append(f"Action record {number} does not explain the preceding empty response.")
        attempts.append(attempt)
        previous_attempt = (attempt, context)
        previous_empty = not (call.get("response") or "").strip()

    return {
        "action_count": actions,
        "identical_action_requests": repeated,
        "observed_action_steps": attempts.count(1),
        "observed_retry_requests": sum(attempt > 1 for attempt in attempts),
        "observed_final_attempts": attempts.count(MAX_ATTEMPTS),
        "max_attempt": max(attempts, default=None),
        "issues": issues,
    }


def inspect_case(status_path, case, protocol, *, verify_repair=False, archived=None):
    """Read one status record and its logs, with archived metrics as a fallback for the reference."""
    archived = archived or {}
    status = flow.read_json(status_path) if status_path.is_file() else {}
    if status.get("case_id", case["case_id"]) != case["case_id"]:
        raise ValueError(f"{status_path.name} does not refer to {case['case_id']}.")
    run_status = status.get("status", "not_run")
    metrics = {key: archived.get(key) for key in METRIC_LABELS}
    if archived.get("retrieval_log_present"):
        metrics["nonempty_retrievals"] = sum(hits > 0 for hits in archived["retrieval_hit_counts"])
    issues = []
    trace = {}
    if status.get("elapsed_seconds") is not None:
        metrics["elapsed_seconds"] = status["elapsed_seconds"]
    if status.get("total_tokens") is not None:
        metrics["diagnosis_tokens"] = status["total_tokens"]

    directory = status.get("artifacts_directory")
    if directory:
        run = (flow.ROOT / directory).resolve()
        private_root = (flow.ROOT / "results/private").resolve()
        if run.parent != private_root or run.name != status.get("run_id"):
            raise ValueError(f"{status_path.name} does not reference the private directory for its run ID.")
        calls_path = run / "api_calls.jsonl"
        if calls_path.is_file():
            calls = load_jsonl(calls_path)
            actions = [call.get("response") or "" for call in calls if call.get("task") == "mcts_action"]
            trace = action_trace(calls, verify_repair)
            metrics.update(
                mcts_actions=len(actions), empty_actions=sum(not text.strip() for text in actions),
                prefix_failures=sum(not prefix_matches(text) for text in actions),
                diagnosis_responses=len(calls),
                identical_action_requests=trace["identical_action_requests"],
                diagnosis_tokens=sum((call.get("usage") or {}).get("total_tokens", 0) for call in calls),
            )
            issues.extend(trace["issues"])
        console_path = run / "console.log"
        if console_path.is_file():
            console = console_path.read_text(encoding="utf-8", errors="replace")
            metrics["console_parse_retries"] = len(RETRY_LOG.findall(console))
            metrics["logged_tool_dispatches"] = len(DISPATCH_LOG.findall(console))
            if verify_repair:
                budgets = [int(limit) for limit in STOP_LOG.findall(console)]
                metrics["ended_action_steps"] = len(budgets)
                if any(limit != MAX_ATTEMPTS for limit in budgets):
                    issues.append("The console recorded an unexpected action attempt budget.")
                if trace and len(budgets) > trace["observed_final_attempts"]:
                    issues.append("The console recorded more exhausted steps than logged final attempts.")
        retrieval = run / "retrieval_calls.jsonl"
        if retrieval.is_file():
            searches = load_jsonl(retrieval)
            metrics["nonempty_retrievals"] = sum(bool(row["results"]) for row in searches)
            if verify_repair and any(row.get("threshold") != protocol["fixed_runtime"]["tool_distance_threshold"]
                                     for row in searches):
                issues.append("A logged retrieval used a different distance threshold.")
        report_path = run / "diagnosis.json"
        report_text = flow.recorded_root_cause(flow.read_json(report_path).get("report")) if report_path.is_file() else ""
        if verify_repair and run_status == "completed":
            try:
                flow.verify_recorded_input(run, status, case)
            except ValueError as error:
                issues.append(str(error))
            if not report_text:
                issues.append("The diagnosis has no saved root-cause text.")

    if verify_repair and run_status == "completed":
        runtime = protocol["fixed_runtime"]
        if any(status.get(key) != runtime[expected] for key, expected in
               [("model", "model"), ("reasoning_effort", "reasoning_effort"), ("embedding_model", "embedding")]):
            issues.append("The diagnosis configuration differs from the frozen protocol.")
        if not trace.get("action_count"):
            issues.append("There are no saved action requests to verify.")
        if trace.get("observed_action_steps") and metrics["ended_action_steps"] == trace["observed_action_steps"]:
            issues.append("Every recorded action step exhausted its attempt budget.")
        if metrics["console_parse_retries"] != trace.get("observed_retry_requests"):
            issues.append("Retry prompts in the API log do not match the console retry count.")
        if not directory or metrics["diagnosis_responses"] != status.get("api_calls"):
            issues.append("The status and raw response logs do not agree on recorded calls.")

    return {
        "case_id": case["case_id"], "status": run_status, "run_id": status.get("run_id"),
        "artifacts_directory": directory, "metrics": metrics,
        "action_check_issues": issues, "max_logged_attempt": trace.get("max_attempt"),
    }


def metric_change(before, after):
    """Show comparable quantities only, leaving missing observations unavailable."""
    return {key: {"baseline": before[key], "retest": after[key],
                  "change": round(after[key] - before[key], 3)
                  if before[key] is not None and after[key] is not None else None}
            for key in METRIC_LABELS}
