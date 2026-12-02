"""Run the revised reporter through the complete Case 2 and 5 diagnoses."""

import argparse
import json
import re

from experiment import (
    ROOT, atomic_json, batch_directory, flow, json_digest, label_input, read_jsonl,
    read_protocol, reporter_prompt,
)
from evaluate_offline import score_prediction


PARSE_RETRIES = re.compile(r"^.*Fail to parse the response, retrying \.\.\.", re.M)
CPU_OBSERVATION = re.compile(r'^\s*Observation: (\{"metric": "cpu_usage"[^\n]*\})\s*$', re.M)


def completed_attempt(directory):
    completed = []
    for path in sorted(directory.glob("attempt-*-status.json")):
        status = flow.read_json(path)
        if status["status"] == "completed":
            completed.append((path, status))
    if len(completed) > 1:
        raise ValueError("More than one completed diagnosis was found: " + directory.name)
    return completed[0] if completed else None


def summarize(attempt, case, protocol):
    status_path, status = attempt
    run = (ROOT / status["artifacts_directory"]).resolve()
    if run.parent != (ROOT / "results/private").resolve() or run.name != status["run_id"]:
        raise ValueError("The status does not point to its private run directory.")
    flow.verify_recorded_input(run, status, case)
    runtime = protocol["fixed_runtime"]
    expected = {"case_id": case["case_id"], "model": runtime["model"], "reasoning_effort": runtime["reasoning_effort"],
                "embedding_model": runtime["embedding"], "live_diagnosis_complete": True}
    if any(status[key] != value for key, value in expected.items()):
        raise ValueError("A completed run used different diagnosis settings.")

    api_log = run / "api_calls.jsonl"
    calls = read_jsonl(api_log)
    retrievals = read_jsonl(run / "retrieval_calls.jsonl") if (run / "retrieval_calls.jsonl").exists() else []
    if len(calls) != status["api_calls"] or any(call["model"] != runtime["model"] for call in calls):
        raise ValueError("The saved responses do not match the run status.")
    if any(search["threshold"] != runtime["tool_distance_threshold"] for search in retrievals):
        raise ValueError("A retrieval used a different threshold.")
    report, label, refine_line, label_line = label_input(calls)
    expected_label_parameters = protocol["archived_inputs"][0]["request_parameters"]
    if not report.strip() or label["messages"][-1]["content"] != reporter_prompt(report):
        raise ValueError("The live label request did not use the revised prompt and its own refined report.")
    if label["request_parameters"] != expected_label_parameters:
        raise ValueError("The live label request used different Luna parameters.")

    observations = {}
    for line, call in enumerate(calls, 1):
        for message in call["messages"]:
            for raw in CPU_OBSERVATION.findall(message.get("content") or ""):
                value = json.loads(raw)
                observations.setdefault(json_digest(value), {"request_line": line, "observation": value})
    score = score_prediction(
        {"case_id": case["case_id"], "status": "completed", "root_cause": report, "labels": label["response"]},
        case["reference_labels"], protocol["label_vocabulary"])
    return {
        "case_id": case["case_id"], "run_id": status["run_id"], "input_sha256": status["input_sha256"],
        "status_path": status_path.relative_to(ROOT).as_posix(), "raw_directory": status["artifacts_directory"],
        "api_log_sha256": flow.digest(api_log), "refined_report_sha256": json_digest(report),
        "refine_response_line": refine_line, "label_response_line": label_line, "revised_prompt_verified": True,
        "response": label["response"], "reference_score": score, "cpu_observations": list(observations.values()),
        "action_responses": sum(call["task"] == "mcts_action" for call in calls),
        "parse_retries": len(PARSE_RETRIES.findall((run / "console.log").read_text(encoding="utf-8"))),
        "retrieval_queries": len(retrievals), "retrievals_with_hits": sum(bool(row["results"]) for row in retrievals),
        "diagnosis_responses": len(calls), "diagnosis_tokens": status["total_tokens"],
        "elapsed_seconds": status["elapsed_seconds"],
    }


def run(name):
    batch = batch_directory(name)
    protocol = read_protocol(batch)
    flow.verify_protocol_inputs(protocol)
    with flow.diagnosis_lock(batch):
        if flow.existing_index()["saved_status_sha256"] != protocol["ada_index_status_sha256"]:
            raise ValueError("The saved Ada index differs from the prepared index.")
        directories = {case["case_id"]: batch / "03_full" / case["case_id"] for case in protocol["cases"]}
        if any(completed_attempt(directory) is None for directory in directories.values()):
            flow.inspect_runtime(batch, protocol, flow.invoke, "03")
            flow.require_command(flow.compose("up", "-d", "--wait", "postgres"), flow.invoke)
        summaries = []
        for case in protocol["cases"]:
            directory = directories[case["case_id"]]
            directory.mkdir(parents=True, exist_ok=True)
            attempt = completed_attempt(directory)
            if attempt is None:
                number = len(list(directory.glob("attempt-*.log"))) + 1
                prefix = f"attempt-{number:02d}"
                status_path = directory / (prefix + "-status.json")
                code = flow.invoke(flow.runner_command(
                    "experiments/run_case.py", "--case", flow.container_path(ROOT / case["source_path"]),
                    "--status-file", flow.container_path(status_path), "--timeout", "900"),
                    log=directory / (prefix + ".log"))
                attempt = completed_attempt(directory)
                if code or attempt is None:
                    raise RuntimeError(f"{case['case_id']} did not complete. Review {prefix}.log before resuming.")
            summary = summarize(attempt, case, protocol)
            summaries.append(summary)
            print(case["case_id"], summary["run_id"], repr(summary["response"]), flush=True)
        atomic_json(batch / "03_full_diagnoses.json",
                    {"protocol_sha256": flow.digest(batch / "protocol.json"), "cases": summaries})


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--batch-name", required=True)
    try:
        run(parser.parse_args().batch_name)
    except (OSError, RuntimeError, ValueError) as error:
        parser.exit(1, str(error) + "\n")
