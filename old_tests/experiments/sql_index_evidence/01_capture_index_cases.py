"""Capture paired index experiments on the dedicated PostgreSQL 12.5 fixture."""

import argparse
from contextlib import closing
from datetime import datetime, timezone
import hashlib
import json
import math
from pathlib import Path
import random
import re
import runpy
import statistics
import sys
import tempfile
import time

import psycopg2
from psycopg2 import sql


ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "experiments"))
from prepare_runtime import diagnostic_input_bytes


LOOKUP = "SELECT * FROM aa WHERE id = %s"
UPDATE = "UPDATE aa SET name0 = repeat(round(random() * 999)::text, %s) WHERE id = %s"
EXTRA_INDEXES = 16
SAMPLES = 12
WARMUP = 12
PHASES = ("control_before", "observed", "control_after")
REFERENCE_CASES = {
    "lookup-01": {"lookup": True, "rows": 240_000, "seed": 219, "extra_indexes": 0, "schema_prefix": "r"},
    "update-01": {"lookup": False, "rows": 60_000, "seed": 219, "extra_indexes": EXTRA_INDEXES, "schema_prefix": "w"},
}
FINAL_CASES = {
    "lookup-02": {"lookup": True, "rows": 120_000, "seed": 331, "extra_indexes": 0, "schema_prefix": "fr_a"},
    "lookup-03": {"lookup": True, "rows": 320_000, "seed": 197, "extra_indexes": 0, "schema_prefix": "fr_b"},
    "update-02": {"lookup": False, "rows": 60_000, "seed": 714, "extra_indexes": 8, "schema_prefix": "fw_a"},
    "update-03": {"lookup": False, "rows": 90_000, "seed": 108, "extra_indexes": 16, "schema_prefix": "fw_b"},
}


def connect():
    return psycopg2.connect(
        host="index-lab", port=5432, dbname="dbot_index_lab", user="lab", connect_timeout=5,
        options="-c statement_timeout=20000 -c lock_timeout=3000 -c timezone=UTC",
    )


def write_json(path, value):
    with path.open("x", encoding="utf-8") as stream:
        json.dump(value, stream, ensure_ascii=False, indent=2, allow_nan=False)
        stream.write("\n")


def iso_timestamp(timestamp):
    return datetime.fromtimestamp(timestamp, timezone.utc).isoformat()


def make_table(cursor, schema, rows, indexes):
    identifier = sql.Identifier(schema)
    cursor.execute(sql.SQL("CREATE SCHEMA {}").format(identifier))
    cursor.execute(sql.SQL("SET search_path TO {}, pg_catalog").format(identifier))
    cursor.execute(
        "CREATE TABLE aa (id bigint NOT NULL, name0 varchar(200) NOT NULL) "
        "WITH (fillfactor = 75, autovacuum_enabled = false)"
    )
    cursor.execute(
        "INSERT INTO aa SELECT i, repeat(lpad(mod(i, 997)::text, 3, '0'), 24) "
        "FROM generate_series(1, %s) AS g(i)", (rows,),
    )
    for index_name, column in indexes:
        cursor.execute(sql.SQL("CREATE INDEX {} ON aa ({})").format(sql.Identifier(index_name), sql.Identifier(column)))
    cursor.execute("ANALYZE aa")


def run_statement(cursor, statement, parameters, *, lookup):
    started_at = time.time()
    started = time.perf_counter_ns()
    cursor.execute(statement, parameters)
    row_count = len(cursor.fetchall()) if lookup else cursor.rowcount
    elapsed = (time.perf_counter_ns() - started) / 1_000_000
    if row_count != 1:
        raise RuntimeError("Every workload statement must return or update exactly one row.")
    return {"at": started_at, "sql": cursor.query.decode(), "rows": row_count, "client_ms": elapsed}


def wal_position(cursor):
    cursor.execute("SELECT pg_current_wal_insert_lsn() - '0/0'::pg_lsn")
    return int(cursor.fetchone()[0])


def index_inventory(collect, schema):
    with closing(connect()) as connection:
        return collect(connection, [], schema=schema)


def measure_phase(collect, directory, phase, schema, rows, indexes, statement, parameters, batch_size, *, lookup):
    directory.mkdir()
    samples = []
    execution_times = []
    with closing(connect()) as connection:
        connection.autocommit = True
        with connection.cursor() as cursor:
            cursor.execute("SET synchronous_commit TO off")
            cursor.execute("SET max_parallel_workers_per_gather TO 0")
            make_table(cursor, schema, rows, indexes)
            before = index_inventory(collect, schema)
            cursor.execute("SELECT setseed(0.27)")
            start = time.time()
            with (directory / "executed-sql.jsonl").open("x", encoding="utf-8") as log:
                for values in parameters[:WARMUP]:
                    event = run_statement(cursor, statement, values, lookup=lookup)
                    log.write(json.dumps({**event, "kind": "warmup"}) + "\n")
                for offset in range(WARMUP, len(parameters) - 1, batch_size):
                    start_lsn = wal_position(cursor)
                    batch_times = []
                    for values in parameters[offset:offset + batch_size]:
                        event = run_statement(cursor, statement, values, lookup=lookup)
                        log.write(json.dumps({**event, "kind": "measurement"}) + "\n")
                        batch_times.append(event["client_ms"])
                    execution_times.extend(batch_times)
                    wal_bytes = wal_position(cursor) - start_lsn
                    cursor.execute(
                        "SELECT tup_returned, tup_updated FROM pg_catalog.pg_stat_database "
                        "WHERE datname = current_database()"
                    )
                    returned, updated = cursor.fetchone()
                    samples.append({
                        "at": time.time(), "statement_latency_ms": statistics.median(batch_times),
                        "wal_bytes_per_statement": wal_bytes / batch_size,
                        "pg_stat_database_tup_returned": int(returned),
                        "pg_stat_database_tup_updated": int(updated),
                    })
                cursor.execute("EXPLAIN (ANALYZE, BUFFERS, FORMAT JSON) " + statement, parameters[-1])
                explained = cursor.fetchone()[0][0]
                plan_sql = cursor.query.decode()
                log.write(json.dumps({"at": time.time(), "kind": "plan_probe", "sql": plan_sql}) + "\n")
            end = time.time()
            after = index_inventory(collect, schema)
    if before["existing_indexes"] != after["existing_indexes"] or len(samples) != SAMPLES:
        raise RuntimeError("The phase did not retain a stable index inventory and complete measurements.")
    expected = len(parameters) - WARMUP - 1
    assert len(execution_times) == expected
    plan = {"statement_sql": plan_sql.removeprefix("EXPLAIN (ANALYZE, BUFFERS, FORMAT JSON) "),
            "explain_sql": plan_sql, "result": explained}
    metrics = {
        "calls": expected, "index_count": len(before["existing_indexes"]),
        "median_client_ms": round(statistics.median(execution_times), 6),
        "p95_client_ms": round(sorted(execution_times)[math.ceil(0.95 * expected) - 1], 6),
        "mean_wal_bytes_per_statement": round(statistics.mean(row["wal_bytes_per_statement"] for row in samples), 4),
    }
    capture = {"phase": phase, "schema": schema, "window": [start, end], "metrics": metrics,
               "plan": plan, "samples": samples, "catalog": before}
    write_json(directory / "capture.json", capture)
    return capture


def diagnostic_evidence(captures):
    observed = captures["observed"]
    start, end = observed["window"]
    series = {}
    definitions = {
        "statement_latency_ms": ("milliseconds", "workload_client"),
        "wal_bytes_per_statement": ("bytes", "postgresql_cluster_lsn_difference"),
        "pg_stat_database_tup_returned": ("rows", "postgresql_database_cumulative_counter"),
        "pg_stat_database_tup_updated": ("rows", "postgresql_database_cumulative_counter"),
    }
    for metric, (unit, source) in definitions.items():
        series[metric] = {
            "values": [sample[metric] for sample in observed["samples"]],
            "timestamps": [sample["at"] for sample in observed["samples"]],
            "unit": unit, "source": source,
        }
    plans = []
    for name, capture in captures.items():
        plans.append({
            "sql": capture["plan"]["statement_sql"],
            "plan": {"window": name, "schema": capture["schema"],
                     "matched_workload_measurements": capture["metrics"], **capture["plan"]["result"]},
        })
    comparison = {
        name: {"schema": capture["schema"], **capture["metrics"],
               "indexes": capture["catalog"]["existing_indexes"]}
        for name, capture in captures.items()
    }
    slow = observed["metrics"]["median_client_ms"] > max(
        captures[name]["metrics"]["median_client_ms"] for name in ("control_before", "control_after")
    )
    return {
        "start_time": str(math.floor(start)), "end_time": str(math.ceil(end)),
        "start_timestamp": iso_timestamp(start), "end_timestamp": iso_timestamp(end), "alerts": [],
        "workload": {
            "query": observed["plan"]["statement_sql"], "comparison": comparison,
            "conditions": "Same table data, matched row IDs, one client, one statement per commit, fresh table per window.",
            "measurements": "Client latency excludes warmup and plan probes. WAL bytes use the isolated cluster's insert LSN.",
            "slow_query_criterion": "The observed median is higher than both control medians.",
        },
        "slow_queries": [observed["plan"]["statement_sql"]] if slow else [],
        "metric_series": series,
        "exceptions": {"workload": {metric: row["values"] for metric, row in series.items()}},
        "database_evidence_context": {**observed["catalog"]["database_evidence_context"], "plan_kind": "actual"},
        "execution_plans": plans, "existing_indexes": observed["catalog"]["existing_indexes"],
    }


def capture_case(collect, output, case_id, *, lookup, rows, seed, extra_indexes, schema_prefix):
    directory = output / case_id
    directory.mkdir()
    batch_size = 10 if lookup else 64
    statement = LOOKUP if lookup else UPDATE
    rng = random.Random(seed)
    ids = rng.sample(range(1, rows + 1), WARMUP + SAMPLES * batch_size + 1)
    parameters = [(item,) if lookup else (24, item) for item in ids]
    primary = [("i_id", "id")]
    observed_indexes = [] if lookup else primary + [(f"i_{i:02d}", "name0") for i in range(1, extra_indexes + 1)]
    captures = {}
    for number, phase in enumerate(PHASES):
        schema = schema_prefix + str(number)
        indexes = observed_indexes if phase == "observed" else primary
        captures[phase] = measure_phase(collect, directory / phase, phase, schema, rows, indexes,
                                        statement, parameters, batch_size, lookup=lookup)
        print(case_id, phase, captures[phase]["metrics"], flush=True)
    case = directory / f"{case_id}.json"
    with case.open("xb") as out:
        out.write(diagnostic_input_bytes(diagnostic_evidence(captures)))
    return {"input": case.relative_to(output).as_posix(), "sha256": hashlib.sha256(case.read_bytes()).hexdigest(),
            "table_rows": rows}


def release_captured_tables(prefix):
    with closing(connect()) as connection:
        connection.autocommit = True
        with connection.cursor() as cursor:
            for number in range(len(PHASES)):
                schema = sql.Identifier(prefix + str(number))
                cursor.execute(sql.SQL("DROP TABLE {}.aa").format(schema))
            cursor.execute("CHECKPOINT")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--batch-name", required=True)
    parser.add_argument("--suite", choices=("reference", "final"), default="reference")
    args = parser.parse_args()
    if not re.fullmatch(r"[a-z0-9][a-z0-9_-]*", args.batch_name):
        parser.error("Choose a lowercase batch name with letters, numbers, hyphens, or underscores.")
    if args.suite == "final":
        specifications = FINAL_CASES
        output = ROOT / "results/final_evaluation" / args.batch_name / "sql_capture"
    else:
        specifications = REFERENCE_CASES
        output = ROOT / "results/sql_index_evidence" / args.batch_name
    if output.exists():
        raise FileExistsError(output)
    schemas = [spec["schema_prefix"] + str(number)
               for spec in specifications.values() for number in range(len(PHASES))]
    with closing(connect()) as connection, connection.cursor() as cursor:
        cursor.execute("SELECT current_database(), current_setting('server_version_num'), version()")
        database, version_num, version = cursor.fetchone()
        if database != "dbot_index_lab" or version_num != "120005":
            raise RuntimeError("Capture requires the dedicated PostgreSQL 12.5 fixture.")
        cursor.execute("SHOW full_page_writes")
        full_page_writes, = cursor.fetchone()
        if args.suite == "final" and full_page_writes != "off":
            raise RuntimeError("Use the final capture launcher to align WAL measurements across windows.")
        cursor.execute("SELECT count(*) FROM pg_catalog.pg_namespace WHERE nspname = ANY(%s)", (schemas,))
        if cursor.fetchone()[0]:
            raise RuntimeError("Start capture on a fresh fixture instance.")
    helpers = runpy.run_path(str(ROOT / "third_party/DB-GPT/multiagents/tools/database_evidence.py"))
    collect = helpers["collect_database_evidence"]
    output.parent.mkdir(parents=True, exist_ok=True)
    scratch = (ROOT / "results/private").resolve()
    if not scratch.is_relative_to(ROOT) or not scratch.is_dir():
        raise RuntimeError("An existing workspace-private staging directory is required.")
    with tempfile.TemporaryDirectory(prefix=".index-lab-", dir=scratch) as temporary:
        staged = Path(temporary) / "batch"
        staged.mkdir()
        cases = {}
        for case_id, spec in specifications.items():
            cases[case_id] = {
                **capture_case(collect, staged, case_id, **spec),
                "reference_labels": ["missing indexes" if spec["lookup"] else "too many indexes"],
            }
            if args.suite == "final":
                release_captured_tables(spec["schema_prefix"])
        for case in cases.values():
            case["input"] = (output / case["input"]).relative_to(ROOT).as_posix()
        protocol = {
            "postgresql": version, "cases": cases,
            "design": "Separate controlled fixture with fresh tables and before/observed/after windows.",
            "dbpa_template_reference": "plan/dbpa-sql-reference.md",
        }
        if args.suite == "reference":
            protocol.update(model="gpt-6-luna", embedding_model="text-embedding-ada-002",
                            reasoning_effort="none", retrieval_distance_threshold=0.4)
        else:
            protocol["capture_specifications"] = specifications
            protocol["lab_settings"] = {"full_page_writes": full_page_writes, "synchronous_commit": "off"}
        write_json(staged / "protocol.json", protocol)
        staged.rename(output)


if __name__ == "__main__":
    main()
