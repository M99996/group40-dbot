"""Run the existing D-Bot diagnosis with a separate copy of its runtime."""

import hashlib
import json
import os
from pathlib import Path
import runpy
import shutil
import subprocess
import sys

from paths import EMBEDDING, INDEX_RECORDS, KNOWLEDGE, LOCAL, LUNA, OLD_EXPERIMENTS, ROOT, SOURCE

HERE = Path(__file__).resolve().parent
LOCAL_INDEX = LOCAL / "DB-GPT-upstream"
INPUT_FIELDS = {
    "start_time", "end_time", "start_timestamp", "end_timestamp", "alerts",
    "workload", "slow_queries", "exceptions", "metric_series", "workload_statistics",
    "database_evidence_context", "execution_plans", "existing_indexes",
}


def sha256(data):
    return hashlib.sha256(data).hexdigest()


def write_json(path, data):
    path.write_text(json.dumps(data, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")


def read_jsonl(path):
    if not path.exists():
        return []
    return [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines() if line.strip()]


def prepare_runtime(runtime):
    import yaml

    ignored = shutil.ignore_patterns(".git", "__pycache__", "webui", "webui_pages",
                                     "img", "materials", "anomaly_trigger", "tests", "alert_results")
    shutil.copytree(SOURCE, runtime, dirs_exist_ok=True, ignore=ignored)
    configs = runtime / "configs"
    for template in configs.glob("*.py.example"):
        template.with_suffix("").write_text(template.read_text(encoding="utf-8-sig"), encoding="utf-8")

    with (configs / "model_config.py").open("a", encoding="utf-8") as stream:
        stream.write('''
EMBEDDING_MODEL = os.environ["DBOT_EMBEDDING_MODEL"]
MODEL_PATH["embed_model"][EMBEDDING_MODEL] = os.environ["OPENAI_API_KEY"]
ONLINE_LLM_MODEL["openai-api"].update({
    "model_name": os.environ["DBOT_MODEL"],
    "api_base_url": os.environ.get("OPENAI_BASE_URL", "https://api.openai.com/v1"),
    "api_key": os.environ["OPENAI_API_KEY"],
})
''')
    with (configs / "diagnose_config.py").open("a", encoding="utf-8") as stream:
        stream.write('''
DIAGNOSTIC_RESULTS_PATH = os.environ.get("DBOT_NATIVE_RESULTS", DIAGNOSTIC_RESULTS_PATH)
POSTGRESQL_CONFIG = {
    "host": os.environ.get("POSTGRES_HOST", "postgres"),
    "port": int(os.environ.get("POSTGRES_PORT", "5432")),
    "user": os.environ.get("POSTGRES_USER", "dbot"),
    "password": os.environ.get("POSTGRES_PASSWORD", "dbot-local-only"),
    "dbname": os.environ.get("POSTGRES_DB", "dbot"),
}
''')
    agent_config = runtime / "multiagents/agent_conf/config.yaml"
    config = yaml.safe_load(agent_config.read_text(encoding="utf-8"))
    config["llm_type"] = LUNA
    agent_config.with_name("config_reproduction.yaml").write_text(
        yaml.safe_dump(config, allow_unicode=True, sort_keys=False), encoding="utf-8"
    )
    return runtime


def configure_environment():
    if not os.environ.get("OPENAI_API_KEY"):
        raise ValueError("OPENAI_API_KEY must be set for a diagnosis.")
    environment = os.environ.copy()
    environment.update(DBOT_API_ONLY="1", DBOT_MODEL=LUNA, DBOT_EMBEDDING_MODEL=EMBEDDING,
                       PYTHONUTF8="1", MPLBACKEND="Agg", ANONYMIZED_TELEMETRY="false")
    environment.pop("DBOT_KNOWLEDGE_BUILD", None)
    environment.pop("DBOT_NATIVE_RESULTS", None)
    environment["DBOT_REASONING_EFFORT"] = os.environ.get("DBOT_REASONING_EFFORT") or "none"
    return environment


def seed_knowledge(runtime):
    # A fresh index built by this tool takes precedence over the existing local index.
    if not (LOCAL / "public-upstream/testing_cases_2.json").is_file():
        raise FileNotFoundError("The public index reference is missing. Run prepare_knowledge.py first.")
    for directory, corpus in ((KNOWLEDGE / "runtime", KNOWLEDGE / "upstream-index-corpus.json"),
                              (LOCAL_INDEX, INDEX_RECORDS / "upstream-index-corpus.json")):
        vectors = directory / "chroma_db"
        metadata = directory / "knowledge_base/info.db"
        if (vectors / "chroma.sqlite3").is_file() and metadata.is_file() and corpus.is_file():
            shutil.copytree(vectors, runtime / "chroma_db")
            shutil.copy2(metadata, runtime / "knowledge_base/info.db")
            return corpus
    raise FileNotFoundError("No local Ada index was found. Run prepare_knowledge.py first.")


def stage_case(case, directory, row):
    source = (ROOT / case["input"]).resolve()
    if not source.is_relative_to(ROOT):
        raise ValueError("The case input must be inside the repository.")
    raw = source.read_bytes()
    data = json.loads(raw)
    if not isinstance(data, dict) or not isinstance(data.get("exceptions"), dict) or not data["exceptions"]:
        raise ValueError("The case requires recorded metrics in an exceptions object.")
    if any(name not in data for name in ("start_time", "end_time")):
        raise ValueError("The case requires start_time and end_time.")
    labels = case.get("reference_labels", data.get("labels"))
    if labels is not None:
        if not isinstance(labels, list) or any(not isinstance(item, str) or not item.strip() for item in labels):
            raise ValueError("Reference labels must be an array of nonempty strings.")
        row["reference_labels"] = labels
    path = directory / "input.json"
    write_json(path, {name: data[name] for name in sorted(INPUT_FIELDS & data.keys())})
    row.update(source_sha256=sha256(raw), evidence_sha256=sha256(path.read_bytes()))
    return path


def read_diagnosis(directory, row, labels):
    candidates = list((directory / "native" / LUNA).glob("*.jsonl"))
    if len(candidates) != 1:
        raise ValueError("D-Bot did not save a single diagnosis report.")
    record = json.loads(candidates[0].read_text(encoding="utf-8"))
    report = record.get("report")
    if not isinstance(report, str) or not report.strip():
        raise ValueError("The saved diagnosis has no report text.")
    (directory / "diagnosis.md").write_text(report, encoding="utf-8")
    row["report"] = f"private/{row['id']}/diagnosis.md"
    calls = read_jsonl(directory / "api_calls.jsonl")
    if not calls:
        raise ValueError("No native model responses were recorded.")
    label_responses = [call.get("response") for call in calls if call.get("task") == "label"]
    prediction = label_responses[-1] if label_responses else None
    row["label_status"] = "invalid"
    if prediction is not None:
        try:
            row["predicted_labels"], _ = labels["parse_labels"](prediction)
        except ValueError:
            pass
        else:
            row["label_status"] = "unscored"
            if "reference_labels" in row:
                expected = {labels["normalize_label"](item) for item in row["reference_labels"]}
                actual = set(row["predicted_labels"])
                row["label_status"] = "match" if actual == expected else "mismatch"
    retrievals = read_jsonl(directory / "retrieval_calls.jsonl")
    row["retrievals"] = len(retrievals)
    row["retrievals_with_hits"] = sum(bool(entry["results"]) for entry in retrievals)
    # This excerpt helps the summary describe what D-Bot reported.
    for line in report.splitlines():
        if line.startswith("| Root Cause") and "|" in line[1:]:
            row["root_cause_excerpt"] = line.split("|", 2)[2].rstrip("| ").strip()[:1800]
            break


def run_case(runtime, environment, case, row, directory, timeout):
    path = stage_case(case, directory, row)
    env = environment.copy()
    env.update(DBOT_API_LOG=str(directory / "api_calls.jsonl"),
               DBOT_NATIVE_RESULTS=str(directory / "native"),
               DBOT_DBPA_EVALUATION="1" if case.get("dbpa_metrics") else "0")
    command = [sys.executable, "-B", str(HERE / "run_native.py"),
               "--anomaly_file", str(path), "--config_file", "config_reproduction.yaml"]
    with (directory / "console.log").open("w", encoding="utf-8") as log:
        process = subprocess.run(command, cwd=runtime, env=env, stdout=log,
                                 stderr=subprocess.STDOUT, timeout=timeout)
    row["exit_code"] = process.returncode
    if process.returncode:
        row.update(status="failed", note="D-Bot exited with an error. See the console log.")
        return
    labels = runpy.run_path(str(OLD_EXPERIMENTS / "evaluate_offline.py"))
    read_diagnosis(directory, row, labels)
    row["status"] = "completed"
