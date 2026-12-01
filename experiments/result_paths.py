"""Locate experiment records and shared resources in their grouped directories."""

from pathlib import Path


ROOT = Path(__file__).resolve().parents[1]
ENVIRONMENT_RESULTS = ROOT / "results/environment_checks"
STANDALONE_RESULTS = ROOT / "results/standalone_runs"
KNOWLEDGE_RESULTS = ROOT / "results/knowledge_index"
ADA_INDEX_RESULTS = KNOWLEDGE_RESULTS / "01_ada_adapted"
UPSTREAM_INDEX_RESULTS = KNOWLEDGE_RESULTS / "02_upstream_restored"
CPU_RESULTS = ROOT / "results/cpu_metric_verification"
CPU_CAPTURE_RESULTS = CPU_RESULTS / "02_capture"
CPU_CAPTURE_CASES = CPU_CAPTURE_RESULTS / "cases"
CPU_CAPTURE_SUMMARY = CPU_CAPTURE_RESULTS / "latest-cpu-capture.json"
CPU_VERIFY_RESULTS = CPU_RESULTS / "03_verify"
DBPA_CPU_RESULTS = ROOT / "results/dbpa_cpu_conversion"
CASE2_RESULTS = ROOT / "results/case_2_reproduction"
CASE2_PREPARE = CASE2_RESULTS / "01_prepare"
CASE2_RUNS = CASE2_RESULTS / "02_runs"
CASE2_ANALYSIS = CASE2_RESULTS / "03_analysis"
CASE2_RUN_NAMES = {
    "20261105T201559128404Z": "01_mpnet",
    "20261113T065744957684Z": "02_ada",
    "20261113T073708312842Z": "03_upstream_restored",
}
CASE2_ADA_STATUS = CASE2_RUNS / "02_ada/status.json"
CASE2_RESTORED_SUMMARY = CASE2_RUNS / "03_upstream_restored/summary.json"


def case2_run_directory(run_id):
    """Read a historical run at its new location, or a new run in private/."""
    name = CASE2_RUN_NAMES.get(run_id)
    if name:
        archived = CASE2_RUNS / name / "private"
        if (archived / "manifest.json").is_file():
            return archived
    return ROOT / "results/private" / run_id
