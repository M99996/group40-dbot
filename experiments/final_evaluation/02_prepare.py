"""Freeze unused DBPA windows and separate SQL evidence pairs for the final evaluation."""

import argparse
from collections import Counter
import gzip
import json
from pathlib import Path
import tempfile

from common import (
    DBPA, HERE, MODEL, PHASES, ROOT, SQL_FIELDS, batch_directory, flow, index_files, relative, verify_hashes,
)
from balanced_inputs import BUSY, CPU_RULE, METRICS, QUOTAS, REFERENCE_LABELS, STREAK, enrich, select_cases
from dbpa import decode_record, encode_case, read_member, read_sources
from offline_audit.audit_cases_offline import native_function, native_helpers
from prepare_runtime import diagnostic_input_bytes


FINAL_QUOTAS = {**QUOTAS, "high_cpu": (("Too_Many_Indexes", 4),)}
UPSTREAM = "https://github.com/hjhhsy120/DBPA/blob/f7e164231d6be4e00eac322d1f2917907d046599/reproduction/"
SQL_RECIPES = {
    "Normal": {
        "template": None, "method": "OLTPBench background transactions",
        "reference": UPSTREAM + "config/README.md",
        "limits": "The archive records no executed statements or transaction configuration for the window.",
    },
    "IO_Bottleneck": {
        "template": None, "method": "OLTPBench background transactions and external I/O pressure",
        "reference": UPSTREAM + "single/io_saturation.sh#L3-L12",
        "limits": "The I/O fault is injected outside SQL. Background statements vary by OLTPBench configuration.",
    },
    "Missing_Indexes": {
        "template": "dbpa_lookup", "reference": UPSTREAM + "utils/fault.py#L34-L40",
        "limits": "The actual parameter values are unavailable.",
    },
    "Too_Many_Indexes": {
        "template": "dbpa_update", "reference": UPSTREAM + "utils/update_sql.py#L30-L45",
        "limits": "The selected column and parameter values vary. The example uses name0.",
    },
    "Concurrent_Insert": {
        "template": "dbpa_insert", "reference": UPSTREAM + "utils/fault.py#L21-L31",
        "default_timed_commit_interval": 500,
        "limits": "The example uses one generated text column. The actual column count and binds are unavailable.",
    },
    "Concurrent_Commit": {
        "template": "dbpa_insert", "reference": UPSTREAM + "utils/fault.py#L58-L68",
        "default_timed_commit_interval": 1,
        "limits": "The example uses one generated text column. The actual transactions are unavailable.",
    },
}


def overlapping(row, used):
    return (row["source_wall_clock_start"] <= used["source_wall_clock_end"]
            and row["source_wall_clock_end"] >= used["source_wall_clock_start"])


def historical_selection(converted):
    history = sorted([*DBPA.glob("05_luna_runs/*/protocol.json"), *DBPA.glob("06_balanced_evaluation/*/protocol.json"),
                      ROOT / "results/sql_index_evidence/readonly-01/protocol.json"])
    exposed_ids = {
        case_id for path in history for case_id in flow.read_json(path)["cases"] if case_id.startswith("dbpa-32-128-")
    }
    with gzip.open(converted / "reference_index.jsonl.gz", "rt", encoding="utf-8") as stream:
        reference = [json.loads(line) for line in stream]
    exposed = [row for row in reference if row["case_id"] in exposed_ids]
    if len(exposed) != len(exposed_ids):
        raise ValueError("A development case was not found in the source reference index.")
    excluded = {row["case_id"] for row in reference if any(overlapping(row, previous) for previous in exposed)}
    groups = select_cases(converted, excluded, quotas=FINAL_QUOTAS)
    return groups, history, exposed_ids, excluded


def prepare_input(staging, prepared, batch, group, case_id, data, *, track, reference):
    position = Path(track) / group / case_id
    filename = position / (case_id + ".json")
    path = staging / filename
    path.parent.mkdir(parents=True)
    if data["alerts"] != [] or {"labels", "description", "reference_labels"}.intersection(data):
        raise ValueError("Unplanned alert or answer data in " + case_id)
    path.write_bytes(diagnostic_input_bytes(data))
    expected = flow.digest(path)
    return {
        "case_id": case_id, "track": track, "group": group, "reference_labels": reference,
        "source_path": relative(prepared / filename), "input_sha256": expected, "source_sha256": expected,
        "run_directory": relative(batch / "02_runs" / position),
    }


def prepare_historical(staging, prepared, batch, groups, archive, columns, labels):
    records = {
        name: read_member(archive, name)[0]
        for name in sorted({entry["archive_member"] for group in groups.values() for entry in group})
    }
    _, lookup, _ = native_helpers()
    scope = {"lookup_recorded_metric": lookup}
    summarize = native_function("multiagents/tools/metric_monitor/anomaly_analysis.py",
                                "_recorded_metric_summaries", scope)
    cases = {}
    by_group = {}
    for group, entries in groups.items():
        by_group[group] = []
        for entry in entries:
            case_id = entry["case_id"]
            record = records[entry["archive_member"]][entry["source_record_index"]]
            window = decode_record(record, columns, labels)
            if encode_case(window) != entry["base_input"] or window.label != entry["source_label"]:
                raise ValueError("The converted window disagrees with the pinned archive: " + case_id)
            data = enrich(record, window, columns)
            if data["workload"] != {} or data["slow_queries"] != [] or set(SQL_FIELDS).intersection(data):
                raise ValueError("A historical window unexpectedly contains SQL evidence: " + case_id)
            scope["anomaly"] = data
            measurements = summarize(METRICS)
            if (set(measurements) != set(METRICS)
                    or any(row["sample_count"] != entry["sample_count"] for row in measurements.values())
                    or measurements[BUSY]["maximum"] != entry["max_busy_percent"]
                    or measurements[STREAK]["maximum"] != entry["max_cpu_streak_seconds"]):
                raise ValueError("D-Bot's recorded reader disagrees with the selected window: " + case_id)
            cases[case_id] = {
                **{key: value for key, value in entry.items() if key != "base_input"},
                **prepare_input(staging, prepared, batch, group, case_id, data, track="dbpa",
                                reference=REFERENCE_LABELS[group]),
            }
            by_group[group].append(case_id)
    return cases, by_group


def verify_capture(folder, capture_entry, lookup, raw_paths):
    reported_by_window = {}
    sql_by_window = []
    expected_indexes = [1, 0 if lookup else None, 1]
    for phase, expected in zip(PHASES, expected_indexes, strict=True):
        plan_path = folder / phase / "capture.json"
        ledger_path = folder / phase / "executed-sql.jsonl"
        raw_paths.extend([plan_path, ledger_path])
        record = flow.read_json(plan_path)
        metrics = record["metrics"]
        catalog = record["catalog"]
        items = catalog["existing_indexes"]
        plan = record["plan"]
        tree = plan["result"]["Plan"]
        scan = tree if lookup else tree["Plans"][0]
        with ledger_path.open(encoding="utf-8") as stream:
            ledger = [json.loads(line) for line in stream]
        sql_by_window.append([row["sql"] for row in ledger])
        counts = Counter(row["kind"] for row in ledger)
        if (metrics["index_count"] != len(items) or (expected is not None and len(items) != expected)
                or not catalog["database_evidence_context"]["transaction_read_only"]
                or (counts["measurement"], counts["warmup"], counts["plan_probe"]) != (metrics["calls"], 12, 1)
                or any(row["rows"] != 1 for row in ledger[:-1])
                or ledger[-1]["sql"] != plan["explain_sql"]
                or not plan["explain_sql"].startswith("EXPLAIN (ANALYZE, BUFFERS, FORMAT JSON) ")
                or scan["Actual Rows"] != 1):
            raise ValueError("The recorded SQL, plan, or read-only inventory is inconsistent: " + str(folder))
        expected_scan = "Seq Scan" if lookup and phase == "observed" else "Index Scan"
        if (scan["Node Type"] != expected_scan
                or (expected_scan == "Index Scan" and scan["Index Name"] != "i_id")
                or (expected_scan == "Seq Scan" and scan["Rows Removed by Filter"] != capture_entry["table_rows"] - 1)):
            raise ValueError("Unexpected access path: " + str(plan_path))
        if not lookup and phase == "observed":
            secondary = [row for row in items if row["name"] != "i_id"]
            if not secondary or any(not row["definition"].endswith("USING btree (name0)") for row in secondary):
                raise ValueError("The observed inventory must contain duplicated name0 indexes: " + str(plan_path))
        reported_by_window[phase] = {**metrics, "scan": scan["Node Type"], "explain_ms": plan["result"]["Execution Time"]}
    if sql_by_window[0] != sql_by_window[1] or sql_by_window[1] != sql_by_window[2]:
        raise ValueError("The three capture windows did not execute matched SQL.")
    observed = reported_by_window["observed"]
    for phase in ("control_before", "control_after"):
        control = reported_by_window[phase]
        if (observed["median_client_ms"] <= control["median_client_ms"]
                or (not lookup and observed["mean_wal_bytes_per_statement"] <= control["mean_wal_bytes_per_statement"])):
            raise ValueError("The measured performance contrast is missing from " + folder.name)
    return reported_by_window


def prepare_sql_pairs(staging, prepared, batch):
    capture_path = batch / "sql_capture/protocol.json"
    capture = flow.read_json(capture_path)
    if (not capture["postgresql"].startswith("PostgreSQL 12.5 ") or len(capture["cases"]) != 4
            or capture.get("lab_settings", {}).get("full_page_writes") != "off"):
        raise ValueError("Expected four controlled PostgreSQL 12.5 captures.")
    cases, pairs = {}, {}
    raw_paths = [capture_path]
    for number, (fixture, entry) in enumerate(capture["cases"].items(), 1):
        archived = ROOT / entry["input"]
        if archived.parent != capture_path.parent / fixture or flow.digest(archived) != entry["sha256"]:
            raise ValueError("The captured diagnostic input changed: " + fixture)
        raw_paths.append(archived)
        group = "missing_indexes" if entry["reference_labels"] == ["missing indexes"] else "too_many_indexes"
        windows = verify_capture(archived.parent, entry, group == "missing_indexes", raw_paths)
        full = flow.read_json(archived)
        if (not full["slow_queries"] or not full["workload"] or full["database_evidence_context"]["plan_kind"] != "actual"
                or [row["plan"]["window"] for row in full["execution_plans"]] != list(PHASES)
                or len(full["existing_indexes"]) != windows["observed"]["index_count"]):
            raise ValueError("The captured case does not expose the SQL, plan, and inventory: " + fixture)
        kept = {key: val for key, val in full.items() if key not in (*SQL_FIELDS, "workload", "slow_queries")}
        metrics_only = {**kept, "workload": {}, "slow_queries": []}
        pair_id = f"sql-{number:02d}"
        pair = {"fixture": fixture, "group": group, "table_rows": entry["table_rows"], "windows": windows,
                "raw_capture": relative(archived.parent), "arms": {}}
        for arm, data in (("metrics_only", metrics_only), ("full_evidence", full)):
            suffix = "a" if arm == "metrics_only" else "b"
            case_id = pair_id + "-" + suffix
            cases[case_id] = {**prepare_input(staging, prepared, batch, group, case_id, data, track="sql_pairs",
                                               reference=entry["reference_labels"]), "pair_id": pair_id, "arm": arm}
            pair["arms"][arm] = case_id
        pairs[pair_id] = pair
    if Counter(pair["group"] for pair in pairs.values()) != {"missing_indexes": 2, "too_many_indexes": 2}:
        raise ValueError("Expected two independent captures for each index fault.")
    return cases, pairs, raw_paths, capture["postgresql"]


def prepare(batch):
    prepared = batch / "01_prepared"
    if prepared.exists():
        raise FileExistsError("This batch already has frozen inputs.")
    converted = DBPA / "03_converted"
    summary_path = converted / "conversion_summary.json"
    summary = flow.read_json(summary_path)
    verify_hashes({relative(converted / name): summary["artifacts_sha256"][name]
                   for name in ("inputs/single.jsonl.gz", "reference_index.jsonl.gz")})
    archive, _, columns, labels, _ = read_sources(DBPA)
    if flow.digest(archive) != summary["source_archive_sha256"]:
        raise ValueError("The DBPA archive differs from the verified conversion.")
    groups, history, exposed_ids, excluded = historical_selection(converted)
    scratch = (ROOT / "results/private").resolve()
    if not scratch.is_relative_to(ROOT):
        raise ValueError("Keep scratch space inside the repository.")
    scratch.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(prefix=".final-evaluation-", dir=scratch) as directory:
        staging = Path(directory) / "prepared"
        staging.mkdir()
        dbpa, cohorts = prepare_historical(staging, prepared, batch, groups, archive, columns, labels)
        sql, pairs, raw_paths, version = prepare_sql_pairs(staging, prepared, batch)
        templates = HERE / "workload_templates.sql"
        (staging / templates.name).write_bytes(templates.read_bytes())
        flow.write_new(staging / "sql_supplements.json", {
            "historical_sql_status": "unavailable",
            "templates": templates.name,
            "notes": "Use the templates as workload provenance. Controlled executions are kept in sql_capture.",
            "recipes": SQL_RECIPES,
            "cases": {case_id: row["source_label_name"] for case_id, row in dbpa.items()},
        })
        cases = {**dbpa, **sql}
        round_robin = [case_id for ids in zip(*cohorts.values(), strict=True) for case_id in ids]
        first_pairs = {group: next(pid for pid, pair in pairs.items() if pair["group"] == group)
                       for group in ("missing_indexes", "too_many_indexes")}
        first_sql = [case for pid in first_pairs.values() for case in pairs[pid]["arms"].values()]
        smoke = [*round_robin[:len(cohorts)], *first_sql]
        later_sql = [case_id for case_id in sql if case_id not in first_sql]
        runtime = flow.read_json(flow.DEFAULT_PROTOCOL)["fixed_runtime"]
        source_files = [archive, summary_path, converted / "inputs/single.jsonl.gz",
                        converted / "reference_index.jsonl.gz", DBPA / "01_source/head.txt",
                        DBPA / "01_source/labels.txt", templates,
                        ROOT / "results/process_evaluation/01_root_cause_rubric.md", *history, *raw_paths]
        protocol = {
            "protocol_id": "dbpa-final-evaluation-v1", "postgresql": version,
            "fixed_runtime": {**{key: val for key, val in runtime.items() if key != "baseline"}, "model": MODEL},
            "ada_build_sha256": flow.existing_index()["saved_status_sha256"], "ada_index_files": index_files(),
            "runtime_sources": flow.source_snapshot(),
            "source_artifacts": {relative(path): flow.digest(path) for path in source_files},
            "prepared_artifacts": {relative(prepared / path.relative_to(staging)): flow.digest(path)
                                   for path in sorted(staging.rglob("*")) if path.is_file()},
            "historical_groups": cohorts, "historical_metrics": list(METRICS), "cpu_rule": CPU_RULE,
            "development_case_ids_excluded": sorted(exposed_ids), "excluded_windows_including_overlap": len(excluded),
            "sql_pairs": pairs, "smoke_order": smoke, "remaining_order": [*round_robin[len(cohorts):], *later_sql],
            "cases": cases,
            "scoring": {
                "normal": "Report valid empty output and false positive separately.",
                "high_cpu": "Audit measured CPU and visible evidence. High CPU is an observation and has no reference cause.",
                "faults": "Grade exact root-cause label sets and per-label evidence separately.",
                "sql_pairs": "Compare the same recorded metrics with and without the SQL evidence package.",
            },
        }
        flow.write_new(staging / "protocol.json", protocol)
        flow.write_new(staging / "preflight.json", {
            "protocol_sha256": flow.digest(staging / "protocol.json"), "historical_cases": len(dbpa),
            "controlled_pairs": len(pairs), "controlled_inputs": len(sql), "smoke_inputs": len(smoke),
            "planned_diagnoses": len(cases), "verified_metrics_per_historical_case": len(METRICS),
            "historical_archive_and_native_reader_verified": True, "matched_sql_and_catalog_verified": True,
            "model_requests_in_preparation": 0,
        })
        staging.rename(prepared)
    print(f"Prepared {len(dbpa)} DBPA windows, {len(pairs)} controlled pairs, and {len(cases)} diagnosis inputs.")
    print("RESULTS", relative(prepared))


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--batch", default="final-02")
    args = parser.parse_args()
    try:
        prepare(batch_directory(args.batch))
    except (OSError, RuntimeError, ValueError) as error:
        parser.exit(1, str(error) + "\n")
