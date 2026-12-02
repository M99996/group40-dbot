"""Preflight or run one phase of the frozen final evaluation."""

import argparse
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timezone
import os

from common import RUNTIME, ROOT, batch_directory, completed_case, flow, load_prepared, run_directory
from trace_review import verify_smoke


def configure(plan):
    expected = plan["fixed_runtime"]
    os.environ.update(DBOT_MODEL=expected["model"], DBOT_REASONING_EFFORT=expected["reasoning_effort"],
                      DBOT_EMBEDDING_MODEL=expected["embedding"], DBOT_USE_RUN_PROFILE="1")


def case_command(case, status_path, *options):
    return flow.runner_command(flow.container_path(RUNTIME), "--case", flow.container_path(ROOT / case["source_path"]),
                               "--status-file", flow.container_path(status_path), "--timeout", "900", *options)


def preflight(batch, plan):
    flow.inspect_runtime(batch, plan, flow.invoke, "offline")
    stamp = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%S%fZ")
    checks = batch / "preflight" / stamp
    checks.mkdir(parents=True)
    samples = [plan["historical_groups"]["normal"][0], next(iter(plan["sql_pairs"].values()))["arms"]["full_evidence"]]
    for case_id in samples:
        case = plan["cases"][case_id]
        status_path = checks / f"{case_id}-status.json"
        flow.require_command(case_command(case, status_path, "--check-only"), flow.invoke,
                             log=checks / f"{case_id}.log")
        status = flow.read_json(status_path)
        settings = plan["fixed_runtime"]
        if (status["status"] != "runtime_check_passed" or not status["check_only"]
                or status["model"] != settings["model"] or status["embedding_model"] != settings["embedding"]
                or status["reasoning_effort"] != settings["reasoning_effort"]):
            raise ValueError("The native offline check differs from the frozen protocol.")
        flow.verify_recorded_input(ROOT / status["artifacts_directory"], status, case)
    print("OFFLINE PREFLIGHT PASSED. No model or embedding requests were made.", flush=True)


def run_one(batch, case, plan):
    directory = run_directory(batch, case)
    directory.mkdir(parents=True, exist_ok=True)
    completed = completed_case(batch, case, plan)
    if completed is None:
        attempt = 1
        while any(directory.glob(f"attempt-{attempt:02d}*")):
            attempt += 1
        prefix = f"attempt-{attempt:02d}"
        status_path = directory / f"{prefix}-status.json"
        code = flow.invoke(case_command(case, status_path), log=directory / f"{prefix}.log")
        completed = completed_case(batch, case, plan)
        if completed is None:
            raise RuntimeError(f"{case['case_id']} did not finish (runner exit {code}). See {directory}.")
    raw, status = completed
    report = directory / "diagnosis.md"
    result = (raw / "diagnosis.md").read_bytes()
    if report.is_file():
        if report.read_bytes() != result:
            raise ValueError("The saved report differs from the raw run: " + case["case_id"])
    else:
        with report.open("xb") as stream:
            stream.write(result)
    print(f"COMPLETE {case['track']} {case['group']} {case['case_id']} {status['run_id']}", flush=True)


def run_phase(batch, plan, stage, jobs):
    order = plan["smoke_order" if stage == "smoke" else "remaining_order"]
    with flow.diagnosis_lock(batch):
        if stage == "remaining":
            verify_smoke(batch, plan)
        if any(completed_case(batch, plan["cases"][case_id], plan) is None for case_id in order):
            flow.inspect_runtime(batch, plan, flow.invoke, stage)
            flow.require_command(flow.compose("up", "-d", "--wait", "postgres"), flow.invoke)
        with ThreadPoolExecutor(max_workers=jobs) as executor:
            for offset in range(0, len(order), jobs):
                futures = [executor.submit(run_one, batch, plan["cases"][case_id], plan)
                           for case_id in order[offset:offset + jobs]]
                for future in futures:
                    future.result()
        if stage == "smoke":
            verify_smoke(batch, plan)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("stage", choices=("preflight", "smoke", "remaining"))
    parser.add_argument("--batch", default="final-02")
    parser.add_argument("--jobs", type=int, choices=(1, 2, 3), default=2)
    args = parser.parse_args()
    try:
        batch = batch_directory(args.batch)
        plan = load_prepared(batch)
        configure(plan)
        if args.stage == "preflight":
            preflight(batch, plan)
        else:
            run_phase(batch, plan, args.stage, args.jobs)
    except (OSError, RuntimeError, ValueError) as error:
        parser.exit(1, str(error) + "\n")
