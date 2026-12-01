"""Shared paths and frozen inputs for the final evaluation."""

from pathlib import Path
import re
import runpy
import sys


HERE = Path(__file__).resolve().parent
EXPERIMENTS = HERE.parent
sys.path[:0] = [str(EXPERIMENTS), str(EXPERIMENTS / "dbpa_cpu_conversion")]

from balanced_inputs import index_files
from five_case_baseline import workflow as flow


ROOT = flow.ROOT
RESULTS = ROOT / "results/final_evaluation"
DBPA = ROOT / "results/dbpa_cpu_conversion/dbpa-32-128-01"
DBPA_SCRIPTS = EXPERIMENTS / "dbpa_cpu_conversion"
RUNTIME = DBPA_SCRIPTS / "balanced_runtime.py"
PHASES = ("control_before", "observed", "control_after")
SQL_FIELDS = ("database_evidence_context", "execution_plans", "existing_indexes")
MODEL = "gpt-6.2-sol"
DIAGNOSIS = runpy.run_path(str(DBPA_SCRIPTS / "05_run_luna.py"))


def batch_directory(name):
    if not re.fullmatch(r"[a-z0-9][a-z0-9_-]*", name):
        raise ValueError("Use a lowercase batch name with letters, digits, underscores, or hyphens.")
    parent = RESULTS.resolve()
    batch = (parent / name).resolve()
    if batch.parent != parent or not parent.is_relative_to(ROOT):
        raise ValueError("Keep the evaluation inside results/final_evaluation.")
    return batch


def relative(path):
    return path.relative_to(ROOT).as_posix()


def verify_hashes(paths):
    for name, expected in paths.items():
        path = (ROOT / name).resolve()
        if not path.is_relative_to(ROOT) or not path.is_file() or flow.digest(path) != expected:
            raise ValueError("A frozen file changed: " + name)


def load_prepared(batch):
    prepared = batch / "01_prepared"
    protocol_path = prepared / "protocol.json"
    state = flow.read_json(prepared / "preflight.json")
    if state.get("protocol_sha256") != flow.digest(protocol_path):
        raise ValueError("The prepared protocol changed after preflight.")
    plan = flow.read_json(protocol_path)
    if plan["protocol_id"] != "dbpa-final-evaluation-v1":
        raise ValueError("Unexpected final evaluation protocol.")
    verify_hashes(plan["source_artifacts"])
    verify_hashes(plan["prepared_artifacts"])
    if (flow.source_snapshot() != plan["runtime_sources"]
            or flow.existing_index()["saved_status_sha256"] != plan["ada_build_sha256"]
            or index_files() != plan["ada_index_files"]):
        raise ValueError("The runner source or frozen Ada index changed after preparation.")
    return plan


def run_directory(batch, case):
    directory = (ROOT / case["run_directory"]).resolve()
    if not directory.is_relative_to(batch / "02_runs"):
        raise ValueError("A run directory points outside the batch.")
    return directory


def completed_case(batch, case, plan):
    return DIAGNOSIS["completed_case"](run_directory(batch, case), case, plan)
