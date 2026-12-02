"""Public DBPA column names and fixed derived aliases used in the balanced test."""

import csv


EXTRA_COLUMNS = (
    "dsk_total_read", "dsk_total_writ", "io_total_read", "io_total_writ",
    "postgresql_conn_Act", "postgresql_conn_LWait", "postgresql_locks_Locks",
    "postgresql_all_insert", "postgresql_all_update", "postgresql_all_delete",
    "postgresql_all_comm", "postgresql_all_roll",
)
BUSY = "cpu_user_and_system_percent"
STREAK = "cpu_high_usage_streak_seconds"


def verified_dbpa_metric_names():
    from dbpa_cpu_conversion.dbpa import DBPA_CPU_RESULTS, verify_asset

    header = DBPA_CPU_RESULTS / "dbpa-32-128-01/01_source/head.txt"
    verify_asset(header, "head.txt")
    (columns,) = csv.reader(header.read_text(encoding="utf-8").splitlines())
    if not set(EXTRA_COLUMNS).issubset(columns):
        raise ValueError("An evaluation metric is missing from the verified DBPA header.")
    return {*EXTRA_COLUMNS, BUSY, STREAK}
