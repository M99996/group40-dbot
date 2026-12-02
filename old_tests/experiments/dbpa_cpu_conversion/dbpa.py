"""Read the pinned DBPA PostgreSQL archive and validate its CPU records."""

from collections import Counter
import csv
from dataclasses import dataclass
from datetime import datetime
import hashlib
import io
import json
import math
from pathlib import Path
import pickle
import re
import subprocess
import sys

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from result_paths import DBPA_CPU_RESULTS


DATA_REVISION = "53c2d93daea8d8a80c8924470a1b8364f0844849"
SCHEMA_REVISION = "f7e164231d6be4e00eac322d1f2917907d046599"
RAW = "https://raw.githubusercontent.com/hjhhsy120"
ASSETS = {
    "32_128.7z": (f"{RAW}/DBPA_dataset/{DATA_REVISION}/32_128.7z", "sha256",
                   "67aa641585dde97c17ea2a4b874e5bc860e338f8bcfd915b3eb1dba9619fd9c0"),
    "head.txt": (f"{RAW}/DBPA/{SCHEMA_REVISION}/evaluation/head.txt", "git_blob_sha1",
                 "7e3670bb44ba90eb8bace80f72deb0939034524e"),
    "labels.txt": (f"{RAW}/DBPA/{SCHEMA_REVISION}/evaluation/labels.txt", "git_blob_sha1",
                   "396ee32ccebcba6db46f6c6c75eb266a7c6a0319"),
    "upstream-dataset-readme.md": (f"{RAW}/DBPA_dataset/{DATA_REVISION}/README.md", "git_blob_sha1",
                                    "1eb4ebc3ebc10eefae169d59ecddbd01b29b127d"),
}
CPU_COLUMNS = {
    "cpu_usage": "total_cpu_usage_usr",
    "cpu_system_usage": "total_cpu_usage_sys",
    "cpu_idle": "total_cpu_usage_idl",
    "cpu_iowait": "total_cpu_usage_wai",
    "cpu_steal": "total_cpu_usage_stl",
}
CONTEXT_COLUMNS = {
    "node_procs_running": "procs_run",
    "node_procs_blocked": "procs_blk",
    "node_load1": "load_avg_1m",
    "node_load5": "load_avg_5m",
    "node_load15": "load_avg_15m",
}
TIME_BASIS = "seconds_since_first_source_sample"
ARCHIVE_TOOL = "tar.exe" if sys.platform == "win32" else "bsdtar"
MEMBER = re.compile(r"(single|compound)/[A-Za-z0-9_+]+_data\.pickle")


def batch_path(name):
    if not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9_-]*", name):
        raise ValueError("Use a batch name containing letters, digits, underscores, or hyphens.")
    batch = (DBPA_CPU_RESULTS / name).resolve()
    if batch.parent != DBPA_CPU_RESULTS.resolve():
        raise ValueError("The batch must be inside the DBPA results directory.")
    return batch


def sha256(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def verify_asset(path, name):
    url, algorithm, expected = ASSETS[name]
    if algorithm == "git_blob_sha1":
        content = path.read_bytes()
        actual = hashlib.sha1(f"blob {len(content)}\0".encode("ascii") + content).hexdigest()
    else:
        actual = sha256(path)
    if actual != expected:
        raise ValueError(f"{path.name} differs from the pinned source fingerprint.")
    return {"url": url, "bytes": path.stat().st_size, "sha256": sha256(path),
            "pinned_hash_type": algorithm, "pinned_hash": expected}


def write_json(path, value):
    path.parent.mkdir(parents=True, exist_ok=True)
    data = json.dumps(value, ensure_ascii=False, indent=2, allow_nan=False) + "\n"
    path.write_bytes(data.encode("utf-8"))


def tar(archive, option, *members):
    try:
        return subprocess.check_output([ARCHIVE_TOOL, option, str(archive), *members])
    except FileNotFoundError as error:
        raise RuntimeError("A libarchive tar executable is required to read 7z archives.") from error


def read_sources(batch):
    source = batch / "01_source"
    assets = {name: verify_asset(source / name, name) for name in ASSETS}
    (columns,) = list(csv.reader((source / "head.txt").read_text(encoding="utf-8").splitlines()))
    required = set(CPU_COLUMNS.values()) | set(CONTEXT_COLUMNS.values())
    if len(columns) != len(set(columns)) or not required.issubset(columns):
        raise ValueError("The DBPA column list is ambiguous or lacks required metrics.")
    labels = dict(line.split(":", 1) for line in (source / "labels.txt").read_text(encoding="utf-8").splitlines())
    labels["normal"] = "Normal"
    archive = source / "32_128.7z"
    listing = tar(archive, "-tf").decode("utf-8").splitlines()
    members = sorted(name for name in listing if name not in {"single/", "compound/"})
    if not members or any(not MEMBER.fullmatch(name) for name in members) or len(set(members)) != len(members):
        raise ValueError("The archive contains unexpected entries or duplicate paths.")
    return archive, assets, columns, labels, members


class DBPAUnpickler(pickle.Unpickler):
    def find_class(self, module, name):
        if (module, name) == ("datetime", "datetime"):
            return datetime
        raise pickle.UnpicklingError(f"Unexpected DBPA pickle global {module}.{name}")


def read_member(archive, member):
    if not MEMBER.fullmatch(member):
        raise ValueError("Expected an exact DBPA member path.")
    data = tar(archive, "-xOf", member)
    if data[:1] != b"\x80" or len(data) < 2 or data[1] not in {3, 4}:
        raise ValueError("Unexpected pickle protocol in " + member)
    stream = io.BytesIO(data)
    records = DBPAUnpickler(stream).load()
    if not isinstance(records, list) or not records or stream.read(1):
        raise ValueError("Expected one nonempty list of DBPA records in " + member)
    return records, data[1]


@dataclass(frozen=True)
class Window:
    source_times: list[datetime]
    offsets: list[int]
    values: dict[str, list[float]]
    label: str
    markers: list[int] | None

    @property
    def steps(self):
        return Counter(end - start for start, end in zip(self.offsets, self.offsets[1:]))


def decode_record(record, columns, labels):
    if not isinstance(record, list) or len(record) not in {2, 3}:
        raise ValueError("A DBPA record must contain samples, an optional marker list, and a label.")
    rows, label = record[0], record[-1]
    markers = record[1] if len(record) == 3 else None
    if not isinstance(label, str) or label not in labels:
        raise ValueError("Unexpected DBPA reference label.")
    if markers is not None and (not isinstance(markers, list) or any(type(item) is not int for item in markers)):
        raise ValueError("Unexpected DBPA marker list.")
    if not isinstance(rows, list) or len(rows) < 2:
        raise ValueError("A DBPA window must contain at least two sampling rows.")

    mapping = CPU_COLUMNS | CONTEXT_COLUMNS
    indices = {key: columns.index(name) + 1 for key, name in mapping.items()}
    values = {key: [] for key in mapping}
    timestamps = []
    for row in rows:
        if not isinstance(row, list) or len(row) != len(columns) + 1:
            raise ValueError("A DBPA row differs from one timestamp plus the published metric columns.")
        timestamp = row[0]
        if not isinstance(timestamp, datetime) or timestamp.tzinfo is not None or timestamp.microsecond:
            raise ValueError("Expected a source wall-clock timestamp with whole seconds and no timezone.")
        if timestamps and timestamp < timestamps[-1]:
            raise ValueError("DBPA source timestamps are out of order.")
        timestamps.append(timestamp)
        for key, index in indices.items():
            value = row[index]
            if type(value) not in {int, float} or not math.isfinite(value) or value < 0:
                raise ValueError("Invalid DBPA value for " + mapping[key])
            if key in CPU_COLUMNS and value > 100:
                raise ValueError("Expected a DBPA CPU mode percentage between 0 and 100.")
            values[key].append(value)
    offsets = [int((stamp - timestamps[0]).total_seconds()) for stamp in timestamps]
    return Window(timestamps, offsets, values, label, markers)


def encode_case(window):
    metric_series = {
        key: {"status": "available", "source": "dbpa_dool", "source_column": column,
              "scope": "database_host", "unit": "percent", "time_basis": TIME_BASIS,
              "timestamps": window.offsets, "values": window.values[key]}
        for key, column in CPU_COLUMNS.items()
    }
    return {
        "start_time": "0", "end_time": str(window.offsets[-1]),
        "alerts": [], "workload": {}, "slow_queries": [],
        "metric_series": metric_series,
        "exceptions": {"cpu": {key: window.values[key] for key in CONTEXT_COLUMNS}},
    }
