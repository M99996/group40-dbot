"""Select balanced DBPA windows and verify their evidence against the pinned archive."""

from collections import defaultdict
import gzip
import json
import math
from pathlib import Path
import re
import tempfile

from dbpa import (
    CONTEXT_COLUMNS, CPU_COLUMNS, TIME_BASIS, batch_path, decode_record, encode_case,
    read_member, read_sources, sha256, write_json,
)
from dbpa_cpu_conversion.recorded_metrics import BUSY, EXTRA_COLUMNS, STREAK
from five_case_baseline import workflow as flow
from offline_audit.audit_cases_offline import native_function, native_helpers
from prepare_runtime import diagnostic_input_bytes


QUOTAS = {
    "normal": (("Normal", 4),),
    "high_cpu": (("Heavy_Workload", 2), ("Too_Many_Indexes", 2)),
    "io_bottleneck": (("IO_Bottleneck", 4),),
    "missing_indexes": (("Missing_Indexes", 4),),
    "too_many_indexes": (("Too_Many_Indexes", 4),),
    "concurrent_writes": (("Concurrent_Insert", 2), ("Concurrent_Commit", 2)),
}
REFERENCE_LABELS = {
    "normal": [],
    "high_cpu": None,
    "io_bottleneck": ["IO_CONTENTION"],
    "missing_indexes": ["missing indexes"],
    "too_many_indexes": ["too many indexes"],
    "concurrent_writes": ["highly concurrent commits or highly concurrent inserts"],
}
METRICS = tuple(CONTEXT_COLUMNS) + tuple(CPU_COLUMNS) + EXTRA_COLUMNS + (BUSY, STREAK)
CPU_RULE = {"user_plus_system_min_percent": 80, "iowait_max_percent": 10,
            "max_sample_gap_seconds": 10, "minimum_streak_seconds": 30}
INDEX_DIRECTORIES = ("chroma_db", "knowledge_base")


def result_path(batch_name, run_name):
    if not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9_-]*", run_name):
        raise ValueError("Use a run name containing letters, digits, underscores, or hyphens.")
    batch = batch_path(batch_name)
    root = (batch / "06_balanced_evaluation").resolve()
    output = (root / run_name).resolve()
    if root.parent != batch or output.parent != root:
        raise ValueError("Keep the evaluation inside its source batch.")
    return output


def cpu_values(case):
    series = case["metric_series"]
    user = series["cpu_usage"]
    busy = [u + s for u, s in zip(user["values"], series["cpu_system_usage"]["values"], strict=True)]
    streak = []
    start = previous = None
    for offset, value, wait in zip(user["timestamps"], busy, series["cpu_iowait"]["values"], strict=True):
        if value >= CPU_RULE["user_plus_system_min_percent"] and wait <= CPU_RULE["iowait_max_percent"]:
            if previous is None or offset - previous > CPU_RULE["max_sample_gap_seconds"]:
                start = offset
            streak.append(offset - start)
            previous = offset
        else:
            streak.append(0)
            start = previous = None
    return busy, streak


def select_cases(converted, excluded, *, quotas=QUOTAS):
    cohorts = defaultdict(list)
    with gzip.open(converted / "reference_index.jsonl.gz", "rt", encoding="utf-8") as ref, \
            gzip.open(converted / "inputs/single.jsonl.gz", "rt", encoding="utf-8") as single:
        for number, line in enumerate(single, 1):
            entry = next((record for raw in ref if (record := json.loads(raw))["bundle"] == "inputs/single.jsonl.gz"),
                         None)
            if entry is None or entry["bundle_line"] != number:
                raise ValueError("The reference index and single-window bundle disagree.")
            if entry["case_id"] not in excluded:
                case = json.loads(line)
                busy, streak = cpu_values(case)
                cohorts[entry["source_label_name"]].append({
                    **entry, "base_input": case, "max_busy_percent": max(busy), "max_cpu_streak_seconds": max(streak),
                })
        if any(json.loads(raw)["bundle"] == "inputs/single.jsonl.gz" for raw in ref):
            raise ValueError("The single-window bundle is incomplete.")

    reserved = []
    groups = {}
    for group, group_quotas in quotas.items():
        groups[group] = []
        for category, count in group_quotas:
            candidates = sorted(
                (entry for entry in cohorts[category]
                 if (entry["max_cpu_streak_seconds"] >= CPU_RULE["minimum_streak_seconds"]) == (group == "high_cpu")),
                key=lambda row: (row["source_wall_clock_start"], row["case_id"]),
            )
            for position in range(count):
                target = round(position * (len(candidates) - 1) / (count - 1))
                eligible = [
                    (abs(index - target), index, entry) for index, entry in enumerate(candidates)
                    if all(entry["source_wall_clock_end"] < used["source_wall_clock_start"]
                           or entry["source_wall_clock_start"] > used["source_wall_clock_end"] for used in reserved)
                ]
                if not eligible:
                    raise ValueError(f"Insufficient distinct {category} windows for {group}.")
                _, _, entry = min(eligible)
                reserved.append(entry)
                groups[group].append(entry)
    return groups


def enrich(record, window, columns):
    case = encode_case(window)
    series = case["metric_series"]
    for column in EXTRA_COLUMNS:
        index = columns.index(column) + 1
        values = [row[index] for row in record[0]]
        if any(type(value) not in (int, float) or not math.isfinite(value) for value in values):
            raise ValueError("Unusable recorded samples in " + column)
        series[column] = {"source": "dbpa_recorded", "source_column": column, "unit": "unknown",
                          "time_basis": TIME_BASIS, "timestamps": window.offsets, "values": values}
    busy, streak = cpu_values(case)
    series[BUSY] = {"source": "dbpa_derived", "source_column": "total_cpu_usage_usr + total_cpu_usage_sys",
                    "unit": "percent", "time_basis": TIME_BASIS, "timestamps": window.offsets, "values": busy}
    series[STREAK] = {
        "source": "dbpa_derived",
        "source_column": "Elapsed span of consecutive samples with user + system CPU >= 80% and I/O wait <= 10%; "
                         "restart after a nonqualifying sample or a sampling gap over 10 seconds",
        "unit": "seconds", "time_basis": TIME_BASIS, "timestamps": window.offsets, "values": streak,
    }
    return case


def index_files():
    runtime = (flow.ROOT / flow.existing_index()["directory"]).parent
    if not (runtime / "knowledge_base/info.db").is_file():
        raise ValueError("The Ada index requires its SQLite knowledge catalog.")
    return {file.relative_to(runtime).as_posix(): sha256(file) for name in INDEX_DIRECTORIES
            for file in sorted((runtime / name).rglob("*")) if file.is_file()}


def prepare(batch_name, run_name):
    batch = batch_path(batch_name)
    output = result_path(batch_name, run_name)
    if output.exists():
        raise FileExistsError(f"The evaluation already exists at {output}.")
    converted = batch / "03_converted"
    summary = flow.read_json(converted / "conversion_summary.json")
    for name in ("inputs/single.jsonl.gz", "reference_index.jsonl.gz"):
        if sha256(converted / name) != summary["artifacts_sha256"][name]:
            raise ValueError("A frozen conversion artifact changed: " + name)
    previous = flow.read_json(batch / "05_luna_runs/luna-04/protocol.json")
    embedding_audit = "experiments/knowledge_index/ada_runtime.py"
    if any(sha256(flow.ROOT / name) != digest for name, digest in previous["runtime_sources"].items()
           if name != embedding_audit):
        raise ValueError("The diagnosis implementation differs from the luna-04 reference.")
    index = flow.existing_index()
    if index["saved_status_sha256"] != previous["ada_build_sha256"]:
        raise ValueError("The Ada build differs from the luna-04 reference.")
    groups = select_cases(converted, set(previous["cases"]))
    archive, assets, columns, labels, _ = read_sources(batch)
    if assets[archive.name]["sha256"] != summary["source_archive_sha256"]:
        raise ValueError("The source archive differs from the conversion.")
    records = {member: read_member(archive, member)[0]
               for member in sorted({entry["archive_member"] for group in groups.values() for entry in group})}
    _, lookup, _ = native_helpers()
    scope = {"lookup_recorded_metric": lookup}
    summarize = native_function("multiagents/tools/metric_monitor/anomaly_analysis.py",
                                "_recorded_metric_summaries", scope)
    output.parent.mkdir(parents=True, exist_ok=True)
    scratch = (flow.ROOT / "results/private").resolve()
    if not scratch.is_relative_to(flow.ROOT):
        raise ValueError("Keep preparation scratch space inside the repository.")
    scratch.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(dir=scratch, prefix=".dbpa-") as directory:
        staging = Path(directory) / output.name
        cases = {}
        for group, chosen in groups.items():
            for entry in chosen:
                case_id = entry["case_id"]
                source = records[entry["archive_member"]][entry["source_record_index"]]
                window = decode_record(source, columns, labels)
                if encode_case(window) != entry["base_input"] or window.label != entry["source_label"]:
                    raise ValueError("The selected input differs from its archive record: " + case_id)
                case = enrich(source, window, columns)
                scope["anomaly"] = case
                measured = summarize(METRICS)
                if (set(measured) != set(METRICS)
                        or any(row["sample_count"] != entry["sample_count"] for row in measured.values())
                        or measured[STREAK]["maximum"] != entry["max_cpu_streak_seconds"]):
                    raise ValueError("D-Bot did not recover the complete metric set for " + case_id)
                relative = Path("groups") / group / case_id / (case_id + ".json")
                target = staging / relative
                target.parent.mkdir(parents=True)
                target.write_bytes(diagnostic_input_bytes(case))
                cases[case_id] = {
                    **{key: value for key, value in entry.items() if key != "base_input"},
                    "group": group, "source_path": (output / relative).relative_to(flow.ROOT).as_posix(),
                    "source_sha256": sha256(target), "input_sha256": sha256(target),
                    "reference_labels": REFERENCE_LABELS[group],
                }
        listed_groups = {name: [row["case_id"] for row in group] for name, group in groups.items()}
        run_order = [case_id for round_ids in zip(*listed_groups.values(), strict=True) for case_id in round_ids]
        write_json(staging / "protocol.json", {
            "protocol_id": "dbpa-balanced-evaluation-v1", "source_archive_sha256": summary["source_archive_sha256"],
            "conversion_summary_sha256": sha256(converted / "conversion_summary.json"),
            "fixed_runtime": previous["fixed_runtime"], "ada_build_sha256": previous["ada_build_sha256"],
            "ada_index_files": index_files(), "source_sha256": flow.source_snapshot(),
            "groups": listed_groups, "run_order": run_order, "cases": cases, "metrics": list(METRICS),
            "cpu_observation_rule": CPU_RULE,
            "embedding_query_scope": "The audited Ada runner permits the verified DBPA header names and fixed "
                                     "derived aliases only in the balanced runtime.",
            "sampling": "Pick windows at evenly spaced chronological ranks within each quota. Exclude prior Luna "
                        "examples, overlapping windows and, outside the CPU group, windows meeting the high-CPU rule.",
            "scoring": "Normal label false positives and explicit normal findings. High-CPU observation assessment "
                       "on four measured windows. Exact D-Bot label-set agreement on the sixteen other fault cases.",
        })
        staging.rename(output)
    print(f"Prepared and checked {len(run_order)} windows with {len(METRICS)} metrics each.")
    print(f"RESULTS: {output.relative_to(flow.ROOT).as_posix()}")
