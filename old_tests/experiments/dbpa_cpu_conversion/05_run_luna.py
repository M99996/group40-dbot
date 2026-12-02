"""Run the two selected DBPA examples through the standard D-Bot runner."""

import argparse
import hashlib
import re

from dbpa import batch_path, sha256
from five_case_baseline import workflow as flow
from prepare_runtime import diagnostic_input_bytes


CASES = ("dbpa-32-128-001793", "dbpa-32-128-004659")


def freeze(batch):
    conversion = batch / "03_converted/conversion_summary.json"
    summary = flow.read_json(conversion)
    examples = {item["case_id"]: item for item in summary["examples"]}
    baseline = flow.read_json(flow.DEFAULT_PROTOCOL)
    cases = {}
    for case_id in CASES:
        example = examples[case_id]
        source = batch / "03_converted" / example["example_file"]
        source_hash = sha256(source)
        if source_hash != summary["artifacts_sha256"][example["example_file"]]:
            raise ValueError("The sample differs from the verified conversion: " + case_id)
        case = flow.read_json(source)
        if (case.get("alerts") != [] or case.get("workload") != {} or case.get("slow_queries") != []
                or diagnostic_input_bytes(case) != source.read_bytes()):
            raise ValueError("Expected the original evidence-only DBPA export: " + case_id)
        series = case["metric_series"]["cpu_usage"]
        cases[case_id] = {
            "case_id": case_id, "source_path": source.relative_to(flow.ROOT).as_posix(),
            "source_sha256": source_hash, "input_sha256": hashlib.sha256(diagnostic_input_bytes(case)).hexdigest(),
            "source_label_name": example["source_label_name"], "source_record_index": example["source_record_index"],
            "expected_cpu_samples": len(series["values"]), "expected_user_cpu_max_percent": max(series["values"]),
        }
    runtime = {key: value for key, value in baseline["fixed_runtime"].items() if key != "baseline"}
    return {
        "protocol_id": "dbpa-converted-examples-luna-smoke-v1",
        "conversion_summary_sha256": sha256(conversion),
        "fixed_runtime": runtime,
        "runtime_sources": {name: sha256(flow.ROOT / name) for name in (
            "experiments/run_case.py", "experiments/prepare_runtime.py", "experiments/compose.yaml",
            "experiments/knowledge_index/ada_runtime.py", "experiments/standalone_runs/run_diagnose_audited.py",
            "third_party/DB-GPT/multiagents/agent_conf/config.yaml",
            "third_party/DB-GPT/multiagents/prompt_templates/alert_context.py",
            "third_party/DB-GPT/multiagents/agents/reporter.py",
            "third_party/DB-GPT/multiagents/agents/solver.py",
            "third_party/DB-GPT/multiagents/environments/dba.py",
            "third_party/DB-GPT/multiagents/environments/role_assigner/role_description.py",
            "third_party/DB-GPT/multiagents/tools/metric_monitor/api.py",
            "third_party/DB-GPT/multiagents/tools/metric_monitor/anomaly_analysis.py",
            "third_party/DB-GPT/multiagents/reasoning_algorithms/tree_of_thought/UCT_vote_function.py",
            "third_party/DB-GPT/prometheus_service_docker/metric_data.py",
        )},
        "ada_build_sha256": flow.existing_index()["saved_status_sha256"],
        "cases": cases, "run_order": list(CASES), "successful_runs_per_case": 1,
        "evaluation": [
            "Check whether both unchanged inputs reach the final diagnosis and label request.",
            "Check whether actual model observations contain the expected measured CPU samples and maximum.",
            "Review which causes are supported by the observations available to the model.",
            "Keep DBPA category names in the evaluation record outside model inputs.",
        ],
    }


def completed_case(directory, case, protocol):
    result = None
    for status_path in sorted(directory.glob("attempt-*-status.json")):
        status = flow.read_json(status_path)
        if status.get("status") != "completed":
            continue
        if result is not None:
            raise ValueError("More than one attempt completed for " + case["case_id"])
        run = (flow.ROOT / status["artifacts_directory"]).resolve()
        if run.parent != (flow.ROOT / "results/private").resolve() or run.name != status["run_id"]:
            raise ValueError("The status points outside its private run directory.")
        flow.verify_recorded_input(run, status, case)
        runtime = protocol["fixed_runtime"]
        if (status.get("case_id") != case["case_id"] or not status.get("live_diagnosis_complete")
                or status["model"] != runtime["model"] or status["reasoning_effort"] != runtime["reasoning_effort"]
                or status["embedding_model"] != runtime["embedding"]):
            raise ValueError("The completed diagnosis is inconsistent with the protocol.")
        result = run, status
    return result


def run_luna(batch_name, run_name):
    if not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9_-]*", run_name):
        raise ValueError("Use a run name containing letters, digits, underscores, or hyphens.")
    batch = batch_path(batch_name)
    output = (batch / "05_luna_runs" / run_name).resolve()
    if output.parent != (batch / "05_luna_runs").resolve() or not output.is_relative_to(batch):
        raise ValueError("The run must be inside the conversion batch.")
    output.mkdir(parents=True, exist_ok=True)
    protocol_file = output / "protocol.json"
    with flow.diagnosis_lock(output):
        protocol = freeze(batch)
        if protocol_file.exists():
            if flow.read_json(protocol_file) != protocol:
                raise ValueError("The inputs or diagnostic settings changed after the run was prepared.")
        else:
            flow.write_new(protocol_file, protocol)
        directories = {case_id: output / "cases" / case_id for case_id in CASES}
        pending = [case_id for case_id in CASES
                   if completed_case(directories[case_id], protocol["cases"][case_id], protocol) is None]
        if pending:
            flow.inspect_runtime(output, protocol, flow.invoke, "05")
            flow.require_command(flow.compose("up", "-d", "--wait", "postgres"), flow.invoke)
        for case_id in CASES:
            case = protocol["cases"][case_id]
            directory = directories[case_id]
            directory.mkdir(parents=True, exist_ok=True)
            result = completed_case(directory, case, protocol)
            if result is None:
                prefix = f"attempt-{len(list(directory.glob('attempt-*.log'))) + 1:02d}"
                status_path = directory / (prefix + "-status.json")
                code = flow.invoke(flow.runner_command(
                    "experiments/run_case.py", "--case", flow.container_path(flow.ROOT / case["source_path"]),
                    "--status-file", flow.container_path(status_path), "--timeout", "900"),
                    log=directory / (prefix + ".log"))
                result = completed_case(directory, case, protocol)
                if code or result is None:
                    raise RuntimeError(f"{case_id} did not complete. See {directory / (prefix + '.log')}.")
            run, status = result
            report = run / "diagnosis.md"
            (directory / "diagnosis.md").write_bytes(report.read_bytes())
            print(f"COMPLETE {case_id} {status['run_id']}", flush=True)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--batch-name", required=True)
    parser.add_argument("--run-name", required=True)
    args = parser.parse_args()
    try:
        run_luna(args.batch_name, args.run_name)
    except (OSError, RuntimeError, ValueError) as error:
        parser.exit(1, str(error) + "\n")
