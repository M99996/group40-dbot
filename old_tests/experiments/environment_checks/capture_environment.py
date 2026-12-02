"""Save reproducibility metadata without serializing environment secrets."""

import hashlib
import json
import os
import platform
import subprocess
import sys
from pathlib import Path

import psycopg2

if not __package__:
    sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from environment_checks.preflight import inspect_environment, write_json
from result_paths import ENVIRONMENT_RESULTS

report = inspect_environment()
connection = psycopg2.connect(host=os.environ.get("POSTGRES_HOST", "postgres"),
                              port=int(os.environ.get("POSTGRES_PORT", "5432")),
                              user=os.environ.get("POSTGRES_USER", "dbot"),
                              password=os.environ.get("POSTGRES_PASSWORD", "dbot-local-only"),
                              dbname=os.environ.get("POSTGRES_DB", "dbot"), connect_timeout=10)
with connection.cursor() as cursor:
    cursor.execute("SELECT version()")
    report["postgresql_server"] = cursor.fetchone()[0]
    cursor.execute("SELECT extname FROM pg_extension ORDER BY extname")
    report["postgresql_extensions"] = [row[0] for row in cursor.fetchall()]
connection.close()
report["embedding_model"] = "sentence-transformers/all-mpnet-base-v2"
report["embedding_snapshots"] = sorted({path.name for path in Path("/models").glob(
    "**/models--sentence-transformers--all-mpnet-base-v2/snapshots/*") if path.is_dir()})
lock = Path(__file__).with_name("requirements-reproduction.lock.txt")
report["dependency_lock_sha256"] = hashlib.sha256(lock.read_bytes()).hexdigest()
report["live_diagnosis_complete"] = False
write_json(ENVIRONMENT_RESULTS / "environment.json", report)
print(json.dumps({"python": report["python"], "postgresql_server": report["postgresql_server"],
                  "embedding_snapshots": report["embedding_snapshots"]}, indent=2))
