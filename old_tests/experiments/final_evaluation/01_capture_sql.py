"""Capture the final suite's four SQL cases on a disposable PostgreSQL 12.5 instance."""

import argparse
from datetime import datetime, timezone
from pathlib import Path
import re
import subprocess
import time


ROOT = Path(__file__).resolve().parents[2]
POSTGRES = "postgres:12.5@sha256:d233caaf92c6114ccc1f903c578308e710a73a5fd36c15fe0999c24a17e32ed1"
RUNNER = "group40-dbot:reproduction"


def docker(*args, capture=False, input_text=None):
    return subprocess.run(["docker", *args], check=True, text=True, capture_output=capture, input=input_text)


def capture(batch):
    if (ROOT / "results/final_evaluation" / batch / "sql_capture").exists():
        raise FileExistsError("SQL evidence for this batch already exists.")
    output = ROOT / "results/private"
    output.mkdir(parents=True, exist_ok=True)
    name = "dbot-final-sql-" + datetime.now(timezone.utc).strftime("%Y%m%d%H%M%S%f")
    network = docker("network", "create", "--internal", name, capture=True).stdout.strip()
    database = None
    try:
        database = docker(
            "run", "--detach", "--rm", "--pull=never", "--name", name,
            "--network", network, "--network-alias", "index-lab", "--cpus", "1", "--memory", "1024m",
            "--tmpfs", "/var/lib/postgresql/data:rw,size=768m",
            "--env", "POSTGRES_USER=lab", "--env", "POSTGRES_DB=dbot_index_lab",
            "--env", "POSTGRES_HOST_AUTH_METHOD=trust", POSTGRES,
            "-c", "autovacuum=off", "-c", "checkpoint_timeout=30min",
            "-c", "max_wal_size=256MB", "-c", "min_wal_size=32MB",
            "-c", "full_page_writes=off", capture=True,
        ).stdout.strip()
        deadline = time.monotonic() + 70
        while True:
            ready = subprocess.run(["docker", "exec", database, "pg_isready", "-h", "127.0.0.1", "-U", "lab",
                                    "-d", "dbot_index_lab"], capture_output=True, check=False)
            if ready.returncode == 0:
                break
            if time.monotonic() > deadline:
                raise RuntimeError("The isolated PostgreSQL instance did not become ready.")
            time.sleep(1)
        template = (Path(__file__).resolve().parent / "workload_templates.sql").read_text(encoding="utf-8")
        docker("exec", "-i", database, "psql", "-X", "-q", "-v", "ON_ERROR_STOP=1", "-U", "lab", "-d",
               "dbot_index_lab", capture=True, input_text=(
                   "BEGIN;\nCREATE TEMP TABLE aa (id bigint, name0 text, observed_at timestamptz);\n"
                   + template + "\nEXECUTE dbpa_insert(1, 1);\nEXECUTE dbpa_lookup(1);\n"
                   "EXECUTE dbpa_update(1, 1);\nROLLBACK;\n"))
        print("PostgreSQL 12.5 accepted and executed all three workload templates in a temporary table.", flush=True)
        docker("run", "--rm", "--pull=never", "--network", network,
               "--mount", f"type=bind,source={ROOT},target=/workspace", "--workdir", "/workspace",
               RUNNER, "python", "-B", "experiments/sql_index_evidence/01_capture_index_cases.py",
               "--batch-name", batch, "--suite", "final")
    except subprocess.CalledProcessError:
        if database:
            subprocess.run(["docker", "logs", "--tail", "35", database], check=False)
        raise
    finally:
        if database:
            docker("stop", "--time", "8", database, capture=True)
        docker("network", "rm", network, capture=True)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--batch", default="final-02")
    args = parser.parse_args()
    if not re.fullmatch(r"[a-z0-9][a-z0-9_-]*", args.batch):
        parser.error("Use a lowercase batch name with letters, digits, underscores, or hyphens.")
    try:
        capture(args.batch)
    except (OSError, RuntimeError, subprocess.CalledProcessError) as error:
        if getattr(error, "stderr", None):
            print(error.stderr.strip())
        parser.exit(1, str(error) + "\n")
