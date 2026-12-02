"""Capture real CPU observations around a bounded PostgreSQL workload."""

import argparse
import hashlib
import json
import os
import statistics
import sys
import time
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timezone
from pathlib import Path

import psycopg2
if not __package__:
    sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

from result_paths import CPU_CAPTURE_CASES, CPU_CAPTURE_SUMMARY, ROOT

SOURCE = ROOT / "third_party/DB-GPT"
sys.path.insert(0, str(SOURCE))
from prometheus_service_docker import prometheus_abnormal_metric as collector

SQL = "SELECT sum(sqrt(i::double precision)) FROM generate_series(1, 500000) AS g(i)"


def write_json(path, value):
    path.write_text(json.dumps(value, indent=2) + "\n", encoding="utf-8")


def connect():
    return psycopg2.connect(host=os.environ.get("POSTGRES_HOST", "database"),
                            port=int(os.environ.get("POSTGRES_PORT", "5432")),
                            dbname=os.environ.get("POSTGRES_DB", "capture"),
                            user=os.environ.get("POSTGRES_USER", "capture"),
                            password=os.environ.get("POSTGRES_PASSWORD", "capture-local-only"),
                            connect_timeout=10,
                            options="-c statement_timeout=10000 -c max_parallel_workers_per_gather=0 -c work_mem=32MB")


def execute_queries(deadline=None, count=None):
    records = []
    connection = connect()
    connection.autocommit = True
    try:
        while (len(records) < count) if count is not None else time.monotonic() < deadline:
            timestamp = time.time()
            started = time.monotonic()
            with connection.cursor() as cursor:
                cursor.execute(SQL)
                value = cursor.fetchone()[0]
            records.append({"started_at": timestamp, "elapsed_seconds": time.monotonic() - started,
                            "result": value})
    finally:
        connection.close()
    return records


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--baseline-seconds", type=int, default=20)
    parser.add_argument("--load-seconds", type=int, default=60)
    parser.add_argument("--recovery-seconds", type=int, default=20)
    parser.add_argument("--clients", type=int, default=4)
    args = parser.parse_args()
    if not (1 <= args.clients <= 4 and 10 <= args.load_seconds <= 120):
        raise ValueError("Capture is limited to four clients and 10-120 seconds of load.")
    if not (10 <= args.baseline_seconds <= 60 and 10 <= args.recovery_seconds <= 60):
        raise ValueError("Baseline and recovery phases must be 10-60 seconds.")
    case_id = datetime.now(timezone.utc).strftime("cpu-capture-%Y%m%dT%H%M%SZ")
    output = CPU_CAPTURE_CASES / case_id
    output.mkdir(parents=True)
    original_path = SOURCE / "test_cases/testing_cases_2.json"
    original_hash = hashlib.sha256(original_path.read_bytes()).hexdigest()
    for attempt in range(30):
        readiness = collector.prometheus("api/v1/query", {"query": collector.prometheus_metrics["cpu_usage"]})
        if readiness.get("data", {}).get("result"):
            break
        time.sleep(2)
    else:
        raise RuntimeError("The CPU query did not become ready.")
    with connect() as connection:
        with connection.cursor() as cursor:
            cursor.execute("SELECT version()")
            postgres_version = cursor.fetchone()[0]
    phases = {}
    phases["baseline"] = {"start": time.time()}
    baseline_queries = execute_queries(count=3)
    time.sleep(max(0, args.baseline_seconds - (time.time() - phases["baseline"]["start"])))
    phases["baseline"]["end"] = time.time()
    print(json.dumps({"phase": "baseline_complete", "case_id": case_id}), flush=True)
    phases["load"] = {"start": time.time()}
    deadline = time.monotonic() + args.load_seconds
    with ThreadPoolExecutor(max_workers=args.clients) as pool:
        futures = [pool.submit(execute_queries, deadline=deadline) for _ in range(args.clients)]
        load_queries = [item for future in futures for item in future.result()]
    phases["load"]["end"] = time.time()
    print(json.dumps({"phase": "load_complete", "queries": len(load_queries)}), flush=True)
    phases["recovery"] = {"start": time.time()}
    time.sleep(args.recovery_seconds)
    phases["recovery"]["end"] = time.time()
    start = int(phases["baseline"]["start"]) + 1
    end = int(phases["recovery"]["end"]) - 1
    snapshot = collector.collect_metric_snapshot(start, end, groups=("cpu",))
    cpu = snapshot["metric_series"]["cpu_usage"]
    if cpu["status"] != "available" or cpu["sample_count"] < 10:
        write_json(output / "failed-snapshot.json", snapshot)
        raise RuntimeError("Capture did not produce a usable required CPU series.")
    cpu.update(scope="docker_desktop_linux_vm",
               definition="Mean user-mode CPU utilization across the Linux VM logical CPUs.")
    expected_count = (end - start) // 3 + 1
    if cpu["sample_count"] != expected_count:
        raise RuntimeError("The required CPU series has missing evaluation timestamps.")
    phase_stats = {}
    for phase, interval in phases.items():
        values = [v for t, v in zip(cpu["timestamps"], cpu["values"])
                  if interval["start"] <= t <= interval["end"]]
        phase_stats[phase] = {"samples": len(values), "minimum": min(values), "maximum": max(values),
                              "mean": statistics.mean(values)}
    baseline_median = statistics.median(row["elapsed_seconds"] for row in baseline_queries)
    load_median = statistics.median(row["elapsed_seconds"] for row in load_queries)
    metadata = {"case_id": case_id, "kind": "new_controlled_workload_capture",
                "historical_case_backfilled": False, "postgresql_version": postgres_version,
                "database_cpu_limit": 1, "clients": args.clients, "phases": phases,
                "cpu_phase_statistics": phase_stats,
                "baseline_query_median_seconds": baseline_median,
                "loaded_query_median_seconds": load_median,
                "query_latency_ratio": load_median / baseline_median,
                "baseline_queries": baseline_queries, "loaded_queries": load_queries,
                "original_case_sha256": original_hash,
                "cpu_scope": "Linux VM aggregate, not PostgreSQL container utilization",
                "llm_calls": 0}
    case = {"start_time": str(start), "end_time": str(end),
            "start_timestamp": datetime.fromtimestamp(start, timezone.utc).isoformat(),
            "end_timestamp": datetime.fromtimestamp(end, timezone.utc).isoformat(),
            "alerts": [], "labels": [], "workload": {SQL: len(load_queries)},
            "slow_queries": [], **snapshot}
    # No alert is fabricated: measured CPU may remain below the high-CPU threshold.
    write_json(output / "case.json", case)
    write_json(output / "capture.json", metadata)
    raw_cpu = collector.prometheus("api/v1/query_range", {
        "query": 'node_cpu_seconds_total{instance="node:9100",mode="user"}',
        "start": start, "end": end, "step": 3})
    write_json(output / "raw-cpu-counters.json", raw_cpu)
    assert hashlib.sha256(original_path.read_bytes()).hexdigest() == original_hash
    summary = {"case_id": case_id, "case_path": (output / "case.json").relative_to(ROOT).as_posix(),
               "sample_count": cpu["sample_count"], "unit": cpu["unit"],
               "phase_statistics": phase_stats, "query_latency_ratio": metadata["query_latency_ratio"],
               "historical_case_backfilled": False, "llm_calls": 0}
    write_json(CPU_CAPTURE_SUMMARY, summary)
    print(json.dumps(summary, indent=2), flush=True)


if __name__ == "__main__":
    main()
