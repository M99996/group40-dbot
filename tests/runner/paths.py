"""Shared paths and model settings for the active test runner."""

from pathlib import Path
import re

ROOT = Path(__file__).resolve().parents[2]
SOURCE = ROOT / "third_party/DB-GPT"
OLD_EXPERIMENTS = ROOT / "old_tests/experiments"
OLD_RESULTS = ROOT / "old_tests/results"
RESULTS = ROOT / "tests/results"
LOCAL = ROOT / ".runtime"
KNOWLEDGE = LOCAL / "tests/knowledge"
INDEX_RECORDS = OLD_RESULTS / "knowledge_index/02_upstream_restored"
LUNA = "gpt-6-luna"
EMBEDDING = "text-embedding-ada-002"
SLUG = re.compile(r"[a-z0-9][a-z0-9_-]{0,63}")
WINDOWS_RESERVED = {"con", "prn", "aux", "nul", *(f"com{i}" for i in range(10)), *(f"lpt{i}" for i in range(10))}


def valid_id(name):
    return isinstance(name, str) and bool(SLUG.fullmatch(name)) and name not in WINDOWS_RESERVED
