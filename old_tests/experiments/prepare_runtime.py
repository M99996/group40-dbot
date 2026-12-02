"""Prepare a disposable working copy and keep upstream inputs unchanged."""

import hashlib
import json
import os
import shutil
from pathlib import Path

from environment_checks.preflight import ROOT, SOURCE

RUNTIME = ROOT / ".runtime" / "DB-GPT-upstream"
DIAGNOSTIC_INPUT_MODE = "evidence_only_v1"
ALLOWED_INPUT_FIELDS = {"start_time", "end_time", "start_timestamp", "end_timestamp",
                        "alerts", "workload", "slow_queries", "exceptions", "metric_series", "workload_statistics",
                        "database_evidence_context", "execution_plans", "existing_indexes"}


def _copy_if_changed(source, destination):
    source_path, destination_path = Path(source), Path(destination)
    if destination_path.exists():
        before, after = source_path.stat(), destination_path.stat()
        if before.st_size == after.st_size:
            if before.st_mtime_ns == after.st_mtime_ns:
                return str(destination_path)
            if (before.st_mtime_ns // 1_000_000_000 == after.st_mtime_ns // 1_000_000_000
                    and hashlib.sha256(source_path.read_bytes()).digest()
                    == hashlib.sha256(destination_path.read_bytes()).digest()):
                return str(destination_path)
    return shutil.copy2(source, destination)


def sanitize_case(data):
    if not isinstance(data, dict) or not isinstance(data.get("exceptions"), dict) or not data["exceptions"]:
        raise ValueError("A diagnosis requires a complete case with recorded exceptions metrics.")
    return {name: value for name, value in data.items() if name in ALLOWED_INPUT_FIELDS}


def diagnostic_input_bytes(data):
    return (json.dumps(sanitize_case(data), indent=2, ensure_ascii=False) + "\n").encode("utf-8")


def prepare_runtime():
    ignored = shutil.ignore_patterns(".git", "__pycache__", "webui", "webui_pages",
                                     "img", "materials", "anomaly_trigger", "tests", "alert_results")
    shutil.copytree(SOURCE, RUNTIME, dirs_exist_ok=True, ignore=ignored, copy_function=_copy_if_changed)
    for template in (RUNTIME / "configs").glob("*.py.example"):
        destination = template.with_suffix("")
        destination.write_text(template.read_text(encoding="utf-8-sig"), encoding="utf-8")
    model_override = '''
# Reproduction settings are supplied at runtime; credentials are never embedded here.
EMBEDDING_MODEL = os.environ.get("DBOT_EMBEDDING_MODEL", "text-embedding-ada-002")
if EMBEDDING_MODEL == "text-embedding-ada-002":
    MODEL_PATH["embed_model"][EMBEDDING_MODEL] = os.environ.get("OPENAI_API_KEY", "")
elif EMBEDDING_MODEL == "all-mpnet-base-v2":
    MODEL_PATH["embed_model"][EMBEDDING_MODEL] = os.environ.get("DBOT_SENTENCE_MODEL", "sentence-transformers/all-mpnet-base-v2")
else:
    raise ValueError("Unsupported reproduction embedding model")
ONLINE_LLM_MODEL["openai-api"].update({
    "model_name": os.environ.get("DBOT_MODEL", "gpt-6-luna"),
    "api_base_url": os.environ.get("OPENAI_BASE_URL", "https://api.openai.com/v1"),
    "api_key": os.environ.get("OPENAI_API_KEY", ""),
})
'''
    with (RUNTIME / "configs/model_config.py").open("a", encoding="utf-8") as stream:
        stream.write(model_override)
    with (RUNTIME / "configs/diagnose_config.py").open("a", encoding="utf-8") as stream:
        stream.write('''
# Database settings refer only to the private Compose network.
POSTGRESQL_CONFIG = {
    "host": os.environ.get("POSTGRES_HOST", "postgres"),
    "port": int(os.environ.get("POSTGRES_PORT", "5432")),
    "user": os.environ.get("POSTGRES_USER", "dbot"),
    "password": os.environ.get("POSTGRES_PASSWORD", "dbot-local-only"),
    "dbname": os.environ.get("POSTGRES_DB", "dbot"),
}
''')
    import yaml

    config = yaml.safe_load((RUNTIME / "multiagents/agent_conf/config.yaml").read_text(encoding="utf-8"))
    config["llm_type"] = os.environ.get("DBOT_MODEL", "gpt-6-luna")
    (RUNTIME / "multiagents/agent_conf/config_reproduction.yaml").write_text(
        yaml.safe_dump(config, allow_unicode=True, sort_keys=False), encoding="utf-8")
    return RUNTIME


def prepare_case(source_case, output_dir):
    source_case = Path(source_case).resolve()
    source_bytes = source_case.read_bytes()
    data = json.loads(source_bytes)
    input_bytes = diagnostic_input_bytes(data)
    path = Path(output_dir) / "input.json"
    with path.open("xb") as stream:
        stream.write(input_bytes)
    return path, {"case_id": source_case.stem,
                  "source_sha256": hashlib.sha256(source_bytes).hexdigest(),
                  "input_sha256": hashlib.sha256(input_bytes).hexdigest(),
                  "ground_truth_labels": data.get("labels", []),
                  "input_mode": DIAGNOSTIC_INPUT_MODE, "removed_fields": sorted(data.keys() - ALLOWED_INPUT_FIELDS)}
