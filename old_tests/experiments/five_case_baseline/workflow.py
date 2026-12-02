"""Coordinate one frozen five-case baseline without changing diagnosis logic."""

from contextlib import contextmanager
from datetime import datetime, timezone
import hashlib
import json
from pathlib import Path
import re
import shutil
import subprocess
import sys


ROOT = Path(__file__).resolve().parents[2]
RESULTS = ROOT / "results/five_case_baseline"
sys.path.insert(0, str(ROOT / "experiments"))
from evaluate_offline import DEFAULT_PROTOCOL, evaluate_records, expected_input_sha256, verify_protocol_inputs
from prepare_runtime import DIAGNOSTIC_INPUT_MODE
from result_paths import UPSTREAM_INDEX_RESULTS


INSPECT_CODE = """
import json, os, sys
sys.path.insert(0, 'experiments')
from environment_checks.preflight import inspect_environment, write_json
report = inspect_environment(check_api=False)
report['embedding_model'] = os.environ.get('DBOT_EMBEDDING_MODEL', 'text-embedding-ada-002')
write_json(sys.argv[1], report)
print(json.dumps({key: report[key] for key in ['configured_model', 'reasoning_effort', 'embedding_model', 'api_key_present']}))
"""


def now():
    return datetime.now(timezone.utc).isoformat()


def digest(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def read_json(path):
    return json.loads(path.read_text(encoding="utf-8"))


def write_new(path, value):
    with path.open("x", encoding="utf-8") as stream:
        stream.write(json.dumps(value, indent=2) + "\n")


def save_state(batch, state):
    temporary = batch / "batch.json.tmp"
    temporary.write_text(json.dumps(state, indent=2) + "\n", encoding="utf-8")
    temporary.replace(batch / "batch.json")


def batch_path(value):
    path = Path(value)
    if not path.is_absolute():
        path = RESULTS / path if len(path.parts) == 1 else ROOT / path
    path = path.resolve()
    if path == RESULTS.resolve() or not path.is_relative_to(RESULTS.resolve()):
        raise ValueError("Batch must be a child of results/five_case_baseline.")
    return path


def container_path(path):
    return "/workspace/" + path.resolve().relative_to(ROOT).as_posix()


def compose(*args):
    return ["docker", "compose", "-f", "experiments/compose.yaml", *args]


def runner_command(*args):
    return compose("run", "--rm", "--pull", "never", "runner", "python", "-B", *args)


def invoke(command, log=None):
    print("COMMAND:", subprocess.list2cmdline(command), flush=True)
    if log is None:
        return subprocess.run(command, cwd=ROOT, check=False).returncode
    with log.open("x", encoding="utf-8") as stream:
        code = subprocess.run(command, cwd=ROOT, stdout=stream,
                              stderr=subprocess.STDOUT, check=False).returncode
    print(log.read_text(encoding="utf-8", errors="replace"), flush=True)
    return code


def require_command(command, command_runner, log=None):
    code = command_runner(command, log=log)
    if code:
        raise RuntimeError("Command failed with exit code " + str(code) + ": " + command[0])


def source_snapshot():
    paths = [path for path in (ROOT / "third_party/DB-GPT").rglob("*")
             if path.is_file() and "__pycache__" not in path.parts
             and (path.suffix in {".py", ".json", ".yaml", ".yml", ".example"})]
    paths += [path for path in (ROOT / "experiments").rglob("*")
              if path.is_file() and "__pycache__" not in path.parts
              and (path.suffix in {".py", ".json", ".yaml", ".txt", ".zip"}
                   or path.name == "Dockerfile")]
    return {path.relative_to(ROOT).as_posix(): digest(path) for path in sorted(set(paths))}


def existing_index():
    directory = ROOT / ".runtime/DB-GPT-upstream/chroma_db"
    status_path = UPSTREAM_INDEX_RESULTS / "upstream-index-status.json"
    if not (directory / "chroma.sqlite3").is_file() or not status_path.is_file():
        raise RuntimeError("Existing Ada index not found; restore it before preparing this batch.")
    status = read_json(status_path)
    if not status.get("ok") or status.get("embedding_model") != "text-embedding-ada-002":
        raise RuntimeError("Saved index status does not describe a successful Ada index.")
    return {"directory": directory.relative_to(ROOT).as_posix(),
            "saved_status_sha256": digest(status_path),
            "saved_collection_counts": status["collection_counts"],
            "note": "Checks existing files and saved build status; makes no embedding requests."}


def inspect_runtime(batch, protocol, command_runner, phase):
    filename = phase + "-runtime-" + datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%S%fZ") + ".json"
    output = batch / filename
    require_command(runner_command("-c", INSPECT_CODE, container_path(output)), command_runner)
    report = read_json(output)
    expected = protocol["fixed_runtime"]
    pairs = [("configured_model", expected["model"]),
             ("reasoning_effort", expected["reasoning_effort"]),
             ("embedding_model", expected["embedding"])]
    for key, value in pairs:
        if report.get(key) != value:
            raise ValueError("Runtime differs from the frozen protocol: " + key)
    if not report.get("api_key_present"):
        raise ValueError("Configure the API key locally before running the batch.")
    return filename


def validate_batch(value):
    batch = batch_path(value)
    state = read_json(batch / "batch.json")
    protocol_path = batch / "protocol.json"
    if digest(protocol_path) != state["protocol_sha256"]:
        raise ValueError("Frozen batch protocol changed.")
    protocol = read_json(protocol_path)
    verify_protocol_inputs(protocol)
    for name, expected in state["source_sha256"].items():
        path = ROOT / name
        if not path.is_file() or digest(path) != expected:
            raise ValueError("Source changed after preparation: " + name)
    if not state.get("prepared"):
        raise ValueError("Preparation did not finish successfully; create a new batch after resolving the error.")
    return batch, state, protocol


def prepare(name=None, command_runner=None):
    command_runner = command_runner or invoke
    name = name or datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%S%fZ")
    if not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9_.-]*", name):
        raise ValueError("Use a batch name containing letters, digits, dots, underscores, or hyphens.")
    protocol = read_json(DEFAULT_PROTOCOL)
    verify_protocol_inputs(protocol)
    if (protocol["pilot_design"]["conditions"] != ["full_dbot"]
            or protocol["pilot_design"]["replicates_per_case"] != 1
            or [case["case_id"] for case in protocol["cases"]]
            != [f"testing_cases_{i}" for i in range(1, 6)]):
        raise ValueError("These scripts require the frozen five-case, one-repeat full_dbot pilot.")
    batch = batch_path(name)
    batch.mkdir(parents=True, exist_ok=False)
    shutil.copyfile(DEFAULT_PROTOCOL, batch / "protocol.json")
    state = {"batch_name": name, "created_at": now(), "protocol_id": protocol["protocol_id"],
             "protocol_sha256": digest(batch / "protocol.json"),
             "source_sha256": source_snapshot(), "prepared": False,
             "run_stage": "not_started", "attempts": {}}
    save_state(batch, state)
    try:
        state["index"] = existing_index()
        require_command(runner_command("-m", "unittest", "discover", "-s", "experiments/offline_audit",
                                      "-p", "test_offline_evaluation.py", "-v"),
                        command_runner, log=batch / "01-offline-tests.log")
        state["offline_tests_passed"] = True
        state["prepare_runtime_report"] = inspect_runtime(batch, protocol, command_runner, "01")
        require_command(compose("up", "-d", "--wait", "postgres"), command_runner)
        state.update(prepared=True, prepared_at=now())
    except Exception as exc:
        state["preparation_error"] = type(exc).__name__ + ": " + str(exc)
        raise
    finally:
        save_state(batch, state)
        print("BATCH:", batch.relative_to(ROOT).as_posix(), flush=True)
    return batch


@contextmanager
def diagnosis_lock(batch):
    lock = RESULTS / ".diagnosis.lock"
    try:
        with lock.open("x", encoding="utf-8") as stream:
            stream.write(json.dumps({"batch": batch.relative_to(ROOT).as_posix(), "started_at": now()}))
    except FileExistsError:
        raise RuntimeError("A diagnosis lock exists. Inspect the active run before removing a stale lock.") from None
    try:
        yield
    finally:
        lock.unlink()


def run_cases(value, command_runner=None):
    command_runner = command_runner or invoke
    batch, state, protocol = validate_batch(value)
    if state.get("scored_at"):
        raise ValueError("This batch has been scored; create a new batch for further attempts.")
    with diagnosis_lock(batch):
        # Recheck effective .env settings before any paid model requests.
        state["run_runtime_report"] = inspect_runtime(batch, protocol, command_runner, "02")
        require_command(compose("up", "-d", "--wait", "postgres"), command_runner)
        state["run_stage"] = "running"
        save_state(batch, state)
        try:
            for number, case in enumerate(protocol["cases"], 1):
                case_id = case["case_id"]
                status_path = batch / f"case-{number}-status.json"
                if case_id in state["attempts"] or status_path.exists():
                    print("SKIP existing attempt:", case_id, flush=True)
                    continue
                validate_batch(batch)
                state["attempts"][case_id] = {"started_at": now(), "status": "started"}
                save_state(batch, state)
                print(f"RUN {number}/5: {case_id} (live model and embedding requests)", flush=True)
                code = command_runner(runner_command("experiments/run_case.py", "--case",
                                      "/workspace/" + case["source_path"], "--status-file",
                                      container_path(status_path)), log=None)
                state["attempts"][case_id].update(finished_at=now(), exit_code=code)
                if not status_path.exists():
                    state["attempts"][case_id]["status"] = "missing_status"
                    raise RuntimeError("No case status was produced; inspect Docker before continuing.")
                status = read_json(status_path)
                if status.get("case_id", case_id) != case_id:
                    raise ValueError("Case status refers to a different case.")
                state["attempts"][case_id]["status"] = status["status"]
                save_state(batch, state)
                if status["status"] == "blocked_api_access":
                    state["run_stage"] = "blocked_api_access"
                    return batch
                if code:
                    print("Case failed; records retained:", case_id, flush=True)
            state["run_stage"] = "finished"
        except BaseException:
            state["run_stage"] = "interrupted"
            raise
        finally:
            save_state(batch, state)
    return batch


def recorded_root_cause(report):
    if isinstance(report, dict):
        value = report.get("root cause", "")
        return value if isinstance(value, str) else ""
    if isinstance(report, str):
        match = re.search(r"(?im)^\|\s*Root Cause\s*\|(.*)\|\s*$", report)
        return match.group(1).strip() if match else ""
    return ""


def verify_recorded_input(run, status, case):
    expected = expected_input_sha256(case)
    path = run / "input.json" if run is not None else None
    if path is None or not path.is_file() or digest(path) != expected or status.get("input_sha256") != expected:
        raise ValueError("Actual input bytes differ from the frozen case: " + case["case_id"])
    if "input_sha256" in case and (status.get("source_sha256") != case["source_sha256"]
                                    or status.get("input_mode") != DIAGNOSTIC_INPUT_MODE):
        raise ValueError("Diagnostic input provenance differs from the frozen case: " + case["case_id"])


def collect_records(batch, protocol):
    records = []
    for number, case in enumerate(protocol["cases"], 1):
        path = batch / f"case-{number}-status.json"
        status = read_json(path) if path.exists() else {}
        if status.get("case_id", case["case_id"]) != case["case_id"]:
            raise ValueError("Wrong case in " + path.name)
        record = {"condition": "full_dbot", "replicate": 1, "case_id": case["case_id"],
                  "status": status.get("status", "not_run"),
                  "input_sha256": status.get("input_sha256"), "run_id": status.get("run_id"),
                  "elapsed_seconds": status.get("elapsed_seconds"), "root_cause": ""}
        run = None
        if status.get("artifacts_directory"):
            run = (ROOT / status["artifacts_directory"]).resolve()
            if not run.is_relative_to((ROOT / "results/private").resolve()):
                raise ValueError("Run artifacts must remain under results/private.")
            if status.get("run_id") and run.name != status["run_id"]:
                raise ValueError("Run directory and run ID differ.")
        calls_path = run / "api_calls.jsonl" if run else None
        calls = [json.loads(line) for line in calls_path.read_text(encoding="utf-8").splitlines()
                 if line.strip()] if calls_path and calls_path.exists() else []
        labels = [call["response"] for call in calls if call.get("task") == "label"]
        record["label_response_count"] = len(labels)
        if len(labels) == 1:
            record["labels"] = labels[0]
        record["api_calls"] = len(calls)
        record["total_tokens"] = sum((call.get("usage") or {}).get("total_tokens", 0) for call in calls)
        record["api_probe_tokens"] = (status.get("api_probe", {}).get("usage") or {}).get("total_tokens", 0)
        diagnosis = run / "diagnosis.json" if run else None
        if diagnosis and diagnosis.exists():
            record["root_cause"] = recorded_root_cause(read_json(diagnosis).get("report"))
        if status.get("status") == "completed":
            verify_recorded_input(run, status, case)
            for key, expected in [("model", protocol["fixed_runtime"]["model"]),
                                  ("reasoning_effort", protocol["fixed_runtime"]["reasoning_effort"]),
                                  ("embedding_model", protocol["fixed_runtime"]["embedding"])]:
                if status.get(key) != expected:
                    raise ValueError("Completed run differs from the protocol: " + key)
        records.append(record)
    return records


def collect_and_score(value):
    batch, state, protocol = validate_batch(value)
    lock = RESULTS / ".diagnosis.lock"
    if lock.exists() and read_json(lock).get("batch") == batch.relative_to(ROOT).as_posix():
        raise RuntimeError("Wait for stage 02 to stop before collecting this batch.")
    if state["run_stage"] not in {"finished", "blocked_api_access", "interrupted"}:
        raise ValueError("Run or stop stage 02 before scoring this batch.")
    predictions_path, score_path = batch / "predictions.json", batch / "score.json"
    if predictions_path.exists() or score_path.exists():
        raise FileExistsError("Evaluation files already exist; they will not be overwritten.")
    records = collect_records(batch, protocol)
    report = evaluate_records(records, protocol)
    write_new(predictions_path, records)
    report.update(protocol_sha256=digest(batch / "protocol.json"),
                  predictions_sha256=digest(predictions_path))
    write_new(score_path, report)
    state.update(scored_at=now(), run_stage_at_scoring=state["run_stage"])
    save_state(batch, state)
    print(json.dumps(report["summaries"], indent=2), flush=True)
    print("SCORE:", score_path.relative_to(ROOT).as_posix(), flush=True)
    from analysis_report import generate_analysis
    generate_analysis(batch)
    return score_path
