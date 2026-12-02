"""Run a user-supplied test specification and write analysis.md for the run."""

import argparse
from datetime import datetime, timezone
import json
import os
from pathlib import Path
import subprocess
import sys
from tempfile import TemporaryDirectory
import time

from diagnosis import configure_environment, prepare_runtime, run_case, seed_knowledge, sha256, write_json
from paths import EMBEDDING, LOCAL, LUNA, RESULTS, ROOT, valid_id
from process_evaluation import evaluate_process_run
from reporting import render, summarize, table_totals
from trace_review import audit_trace
from usage import summarize_usage

def validate(spec):
    if not isinstance(spec, dict):
        raise ValueError("The specification must be a JSON object.")
    if not valid_id(spec.get("name")):
        raise ValueError("Provide a test name using lowercase letters, digits, hyphens or underscores.")
    if not is_text(spec.get("purpose")):
        raise ValueError("Describe the test purpose in a nonempty string.")
    kind = spec.get("kind")
    if kind not in ("diagnosis", "check"):
        raise ValueError("The test kind must be diagnosis or check.")
    key = "cases" if kind == "diagnosis" else "checks"
    require_fields(spec, {"name", "purpose", "kind", "timeout_seconds", key})
    tasks = spec.get(key)
    if not isinstance(tasks, list) or not tasks:
        raise ValueError(f"The specification needs at least one item in {key}.")
    timeout = spec.get("timeout_seconds", 1800)
    if type(timeout) is not int or timeout <= 0:
        raise ValueError("timeout_seconds must be a positive integer.")
    seen = set()
    for task in tasks:
        if not isinstance(task, dict) or not valid_id(task.get("id")) or task["id"] in seen:
            raise ValueError("Each item needs a unique ID with the same format as the test name.")
        seen.add(task["id"])
        if "condition" in task and not is_text(task["condition"]):
            raise ValueError("condition must be a nonempty string.")
        if kind == "diagnosis":
            require_fields(task, {"id", "condition", "input", "reference_labels", "dbpa_metrics"})
            path = task.get("input")
            if not is_text(path) or Path(path).anchor or ".." in Path(path).parts:
                raise ValueError("A case input must be a repository-relative path.")
            if "reference_labels" in task:
                labels = task["reference_labels"]
                if not isinstance(labels, list) or not all(is_text(label) for label in labels):
                    raise ValueError("reference_labels must be an array of nonempty strings.")
            if "dbpa_metrics" in task and type(task["dbpa_metrics"]) is not bool:
                raise ValueError("dbpa_metrics must be true or false.")
        else:
            require_fields(task, {"id", "condition", "args"})
            args = task.get("args")
            if not isinstance(args, list) or not args or not all(is_text(arg) for arg in args):
                raise ValueError("A check needs a nonempty list of Python command arguments.")
    return tasks, timeout


def is_text(value):
    return isinstance(value, str) and bool(value.strip())


def require_fields(entry, allowed):
    unknown = entry.keys() - allowed
    if unknown:
        raise ValueError("Unknown specification fields " + ", ".join(sorted(unknown)) + ".")


def run_check(task, item, directory, timeout):
    # Offline checks use the current interpreter and do not inherit the Luna key.
    env = {name: value for name, value in os.environ.items() if name != "OPENAI_API_KEY"}
    with (directory / "console.log").open("w", encoding="utf-8") as log:
        process = subprocess.run([sys.executable, "-B", *task["args"]], cwd=ROOT,
                                 stdout=log, stderr=subprocess.STDOUT, env=env, timeout=timeout)
    item["exit_code"] = process.returncode
    item["status"] = "completed" if process.returncode == 0 else "failed"
    if process.returncode:
        item["note"] = f"Python exited with code {process.returncode}."


def run_items(tasks, rows, directory, timeout, action):
    for task, item in zip(tasks, rows):
        item_folder = directory / task["id"]
        item_folder.mkdir()
        clock = time.monotonic()
        try:
            action(task, item, item_folder, timeout)
        except subprocess.TimeoutExpired:
            item.update(status="timeout", note=f"Reached the {timeout} s time limit.")
        except KeyboardInterrupt:
            item.update(status="cancelled", note="Run interrupted.")
            raise
        except (ValueError, OSError) as error:
            item.update(status="failed", note=str(error))
        finally:
            item["seconds"] = round(time.monotonic() - clock, 3)
            if (item_folder / "console.log").is_file():
                item["log"] = f"private/{item['id']}/console.log"


def save_trace_reviews(rows, private):
    for item in rows:
        folder = private / item["id"]
        if not folder.is_dir():
            continue
        try:
            review = audit_trace(folder, expected_input_sha256=item.get("evidence_sha256"), expected_model=LUNA)
            write_json(folder / "trace-review.json", review)
        except Exception as error:
            # Preserve the diagnosis and its report if the audit itself fails.
            item["trace_review_status"] = "incomplete"
            item["trace_review_error"] = type(error).__name__
        else:
            item["trace_review_status"] = review["status"]
            item["trace_review"] = f"private/{item['id']}/trace-review.json"


def execute(spec, spec_digest, tasks, timeout, *, process_review=False):
    started = time.monotonic()
    timestamp = datetime.now(timezone.utc)
    run_id = timestamp.strftime("%Y%m%dT%H%M%S%fZ")
    batch = RESULTS / spec["name"] / run_id
    if not batch.resolve().is_relative_to(RESULTS.resolve()):
        raise ValueError("The run path must stay inside the results directory.")
    batch.mkdir(parents=True)
    private = batch / "private"
    private.mkdir()
    journal = private / "usage.jsonl"
    protocol = dict(spec, timeout_seconds=timeout, spec_sha256=spec_digest)
    mode = spec["kind"]
    if mode == "diagnosis":
        protocol.update(requested_model=LUNA, embedding_model=EMBEDDING,
                        reasoning_effort=os.environ.get("DBOT_REASONING_EFFORT") or "none")
    if process_review:
        protocol["process_review"] = True
    write_json(batch / "protocol.json", protocol)
    rows = [dict(id=task["id"], condition=task.get("condition"), status="not run") for task in tasks]
    run = {key: spec[key] for key in ("name", "purpose", "kind")}
    run.update(run_id=run_id, started_utc=timestamp.isoformat(), items=rows)
    if process_review:
        run["process_review"] = {"status": "pending", "recorded_cases": 0, "total_cases": len(rows)}
    print("Run folder:", batch, flush=True)
    try:
        if mode == "diagnosis":
            environment = configure_environment()
            environment["DBOT_USAGE_LOG"] = str(journal)
            scratch = (LOCAL / "tests/runs").resolve()
            if not scratch.is_relative_to(ROOT):
                raise ValueError("The runtime folder must stay inside the repository.")
            scratch.mkdir(parents=True, exist_ok=True)
            with TemporaryDirectory(prefix="dbot-", dir=scratch) as working:
                runtime = prepare_runtime(Path(working))
                corpus = seed_knowledge(runtime)
                environment["DBOT_EMBEDDING_CORPUS"] = str(corpus)
                run["knowledge_corpus_sha256"] = sha256(corpus.read_bytes())

                def diagnose(task, item, folder, limit):
                    return run_case(runtime, environment, task, item, folder, limit)

                run_items(tasks, rows, private, timeout, diagnose)
        else:
            run_items(tasks, rows, private, timeout, run_check)
    except KeyboardInterrupt:
        run.update(error="Run interrupted.", cancelled=True)
    except (OSError, ValueError) as error:
        run["error"] = str(error)
    except Exception as error:
        run["error"] = f"Run stopped during setup or execution ({type(error).__name__})."
        raise
    finally:
        completed = sum(item["status"] == "completed" for item in rows)
        run["status"] = ("completed" if completed == len(rows) else "partial" if completed else "failed")
        if run.get("cancelled"):
            run["status"] = "cancelled"
        elif run.get("error") and run["status"] == "completed":
            run["status"] = "partial"
        if mode == "diagnosis":
            save_trace_reviews(rows, private)
        try:
            run["summary"], run["summary_source"] = summarize(run, journal)
        except KeyboardInterrupt:
            run.update(summary="The summary step was interrupted.", summary_source="tool",
                       status="cancelled", cancelled=True)
        if process_review and run.get("cancelled"):
            run["process_review"]["status"] = "cancelled"
        run["usage"] = summarize_usage(journal)
        if not process_review:
            run["usage"].pop("process_review")
        run["usage_total"] = table_totals(run["usage"])
        run["elapsed_seconds"] = round(time.monotonic() - started, 3)
        write_json(batch / "run.json", run)
        (batch / "analysis.md").write_text(render(run), encoding="utf-8")
    if process_review and not run.get("cancelled"):
        result = evaluate_process_run(batch)
        print("Analysis:", batch / "analysis.md")
        return result
    print("Analysis:", batch / "analysis.md")
    return 0 if run["status"] == "completed" else 1


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    command = parser.add_mutually_exclusive_group(required=True)
    command.add_argument("--spec", type=Path, help="Path to a JSON test specification.")
    command.add_argument("--resume-process-review", type=Path, help="Resume scoring a saved run with process review enabled.")
    parser.add_argument("--process-review", action="store_true", help="Send blind evidence packets to the configured Luna reviewer.")
    args = parser.parse_args()
    try:
        if args.resume_process_review is not None:
            batch = args.resume_process_review.resolve()
            if not batch.is_relative_to(RESULTS.resolve()):
                raise ValueError("Select a saved run within the results directory.")
            result = evaluate_process_run(batch)
            print("Analysis:", batch / "analysis.md")
            return result
        raw = args.spec.read_bytes()
        specification = json.loads(raw)
        tasks, timeout = validate(specification)
        if args.process_review and specification["kind"] != "diagnosis":
            raise ValueError("Process evaluation requires a diagnosis specification.")
    except (OSError, ValueError) as error:
        parser.error(str(error))
    return execute(specification, sha256(raw), tasks, timeout, process_review=args.process_review)


if __name__ == "__main__":
    raise SystemExit(main())
