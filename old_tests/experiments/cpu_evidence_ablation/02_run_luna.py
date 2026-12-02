"""Run one live Luna diagnosis per arm of the recorded Case 2 and 5 comparison."""

import argparse
import hashlib
import json
from pathlib import Path
import re
import sys

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "five_case_baseline"))
import workflow as flow
from prepare_runtime import DIAGNOSTIC_INPUT_MODE


ROOT = flow.ROOT
RESULTS = ROOT / "results/cpu_evidence_ablation"
INPUTS = RESULTS / "cpu-evidence-01"
BASELINE = ROOT / "results/five_case_baseline/action-retry-01"
ORDER = ("case-2-a", "case-2-b", "case-5-b", "case-5-a")
RUNTIME_FILES = {
    "experiments/compose.yaml", "experiments/prepare_runtime.py", "experiments/run_case.py",
    "experiments/environment_checks/preflight.py", "experiments/knowledge_index/ada_runtime.py",
    "experiments/standalone_runs/run_diagnose_audited.py",
}


def batch_directory(name):
    if not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9_.-]*", name):
        raise ValueError("Use a batch name containing letters, digits, dots, underscores, or hyphens.")
    path = RESULTS / name
    if path.resolve().parent != RESULTS.resolve():
        raise ValueError("The batch must be a direct child of the CPU evidence results directory.")
    return path


def make_protocol():
    source = INPUTS / "comparison.json"
    source_cases = {case["case_id"]: case for case in flow.read_json(source)["cases"]}
    archive = flow.read_json(BASELINE / "protocol.json")
    reference = {case["case_id"]: case["reference_labels"] for case in archive["cases"]}
    index = flow.existing_index()
    if index["saved_status_sha256"] != flow.read_json(BASELINE / "batch.json")["index"]["saved_status_sha256"]:
        raise ValueError("The current Ada build record differs from the reference batch.")
    snapshots = {path: sha for path, sha in flow.source_snapshot().items()
                 if path.startswith("third_party/DB-GPT/") or path in RUNTIME_FILES}
    runtime_hash = hashlib.sha256(json.dumps(snapshots, sort_keys=True).encode("utf-8")).hexdigest()
    conditions = {}
    for name in ORDER:
        _, number, arm = name.split("-")
        case_id = "testing_cases_" + number
        key = "recorded" if arm == "a" else "cpu_alert_value_masked"
        condition = source_cases[case_id]["conditions"][key]
        path = (INPUTS / condition["input"]).resolve()
        if not path.is_relative_to(INPUTS.resolve()) or flow.digest(path) != condition["input_sha256"]:
            raise ValueError("Prepared input differs from its offline fingerprint: " + name)
        conditions[name] = {"case_id": case_id, "arm": arm.upper(), "variant": key,
                            "source_path": path.relative_to(ROOT).as_posix(),
                            "input_sha256": condition["input_sha256"], "reference_labels": reference[case_id]}
    for number, expect_equal in (("2", False), ("5", True)):
        a, b = (conditions[f"case-{number}-{arm}"]["input_sha256"] for arm in ("a", "b"))
        if (a == b) != expect_equal:
            raise ValueError("Prepared input treatment differs from the planned pair for Case " + number)
    return {"protocol_id": "dbot-luna-recorded-cpu-alert-ab-v1",
            "offline_comparison_sha256": flow.digest(source), "runtime_source_sha256": runtime_hash,
            "fixed_runtime": archive["fixed_runtime"], "label_vocabulary": archive["label_vocabulary"],
            "ada_index_status_sha256": index["saved_status_sha256"], "run_order": list(ORDER),
            "conditions": conditions, "repeats_per_arm": 1,
            "case_2_treatment": "Withhold the numeric CPU alert value. Preserve the alert type and threshold.",
            "case_5_treatment": "Both arms use the same input bytes.",
            "measured_cpu_series": "Absent in every arm."}


def completed_status(directory, condition, protocol):
    completed = []
    for path in sorted(directory.glob("attempt-*-status.json")):
        status = flow.read_json(path)
        if status.get("status") != "completed":
            continue
        run = (ROOT / status["artifacts_directory"]).resolve()
        if run.parent != (ROOT / "results/private").resolve() or run.name != status["run_id"]:
            raise ValueError("The completed status does not point to its private run directory.")
        flow.verify_recorded_input(run, status,
                                   {"case_id": condition["case_id"], "input_sha256": condition["input_sha256"],
                                    "source_sha256": condition["input_sha256"]})
        runtime = protocol["fixed_runtime"]
        settings = {"model": runtime["model"], "reasoning_effort": runtime["reasoning_effort"],
                    "embedding_model": runtime["embedding"], "input_mode": DIAGNOSTIC_INPUT_MODE,
                    "live_diagnosis_complete": True}
        if any(status.get(key) != value for key, value in settings.items()):
            raise ValueError("The completed status differs from the frozen live experiment.")
        completed.append((path, status, run))
    if len(completed) > 1:
        raise ValueError("The arm has multiple completed diagnoses although only one is planned.")
    return completed[0] if completed else None


def run_batch(name):
    batch = batch_directory(name)
    batch.mkdir(parents=True, exist_ok=True)
    with flow.diagnosis_lock(batch):
        protocol = make_protocol()
        frozen = batch / "protocol.json"
        if frozen.is_file():
            if flow.read_json(frozen) != protocol:
                raise ValueError("The evidence, saved index, or runtime sources changed after preparation.")
        else:
            flow.write_new(frozen, protocol)
        pending = [arm for arm in ORDER if not completed_status(batch / arm, protocol["conditions"][arm], protocol)]
        if not pending:
            print("All four diagnoses are already saved.", flush=True)
            return
        flow.inspect_runtime(batch, protocol, flow.invoke, "02")
        flow.require_command(flow.compose("up", "-d", "--wait", "postgres"), flow.invoke)
        for arm in pending:
            condition = protocol["conditions"][arm]
            source = ROOT / condition["source_path"]
            if flow.digest(source) != condition["input_sha256"]:
                raise ValueError("Prepared input changed before the run: " + arm)
            directory = batch / arm
            directory.mkdir(exist_ok=True)
            attempt = len(list(directory.glob("attempt-*.log"))) + 1
            prefix = f"attempt-{attempt:02d}"
            status_path = directory / (prefix + "-status.json")
            print("RUN", arm, flush=True)
            code = flow.invoke(flow.runner_command(
                "experiments/run_case.py", "--case", flow.container_path(source),
                "--status-file", flow.container_path(status_path), "--timeout", "900"),
                log=directory / (prefix + ".log"))
            result = completed_status(directory, condition, protocol)
            if code or not result:
                raise RuntimeError(f"{arm} did not complete. Review {prefix}.log and the saved status before resuming.")
            print("COMPLETE", arm, result[1]["run_id"], flush=True)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--batch-name", required=True)
    args = parser.parse_args()
    try:
        run_batch(args.batch_name)
    except (OSError, RuntimeError, ValueError) as error:
        parser.exit(1, str(error) + "\n")
