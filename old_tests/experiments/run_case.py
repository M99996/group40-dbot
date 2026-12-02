"""Run the upstream diagnostic entry point with an evidence-only input and a run manifest."""

import argparse
import json
import os
import subprocess
import sys
import time
from datetime import datetime, timezone
from pathlib import Path

from environment_checks.preflight import ROOT, SOURCE, probe_api, write_json
from prepare_runtime import prepare_case, prepare_runtime
from result_paths import STANDALONE_RESULTS, UPSTREAM_INDEX_RESULTS


def root_cause_text(report):
    if isinstance(report, dict):
        value = report.get("root cause")
        return value.strip() if isinstance(value, str) else ""
    if isinstance(report, str):
        # The upstream reporter serializes its result as a Markdown table.
        for line in report.splitlines():
            cells = line.strip().split("|", 2)
            if len(cells) == 3 and not cells[0] and cells[1].strip().lower() == "root cause":
                return cells[2].strip().removesuffix("|").strip()
    return ""


def save_completed_diagnosis(record_path, output, manifest):
    record = json.loads(record_path.read_text(encoding="utf-8"))
    report = record.get("report")
    if not root_cause_text(report):
        raise RuntimeError("The saved report has no root cause analysis.")
    calls = [json.loads(line) for line in (output / "api_calls.jsonl").read_text(encoding="utf-8").splitlines()
             if line.strip()]
    if not calls:
        raise RuntimeError("No real model responses were recorded for this run.")
    write_json(output / "diagnosis.json", record)
    if isinstance(report, str):
        (output / "diagnosis.md").write_text(report, encoding="utf-8")
    manifest.update(status="completed", live_diagnosis_complete=True, api_calls=len(calls),
                    total_tokens=sum((call.get("usage") or {}).get("total_tokens", 0) for call in calls))


def write_run_status(output, manifest, status_path=None):
    write_json(output / "manifest.json", manifest)
    summary = {key: value for key, value in manifest.items() if key not in {"error", "ground_truth_labels"}}
    summary["artifacts_directory"] = output.relative_to(ROOT).as_posix()
    write_json(status_path or STANDALONE_RESULTS / "latest-status.json", summary)


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--case", type=Path, default=SOURCE / "test_cases/testing_cases_2.json")
    parser.add_argument("--check-only", action="store_true")
    parser.add_argument("--initialize-knowledge", action="store_true")
    parser.add_argument("--timeout", type=int, default=None)
    parser.add_argument("--status-file", type=Path)
    args = parser.parse_args()
    run_id = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%S%fZ")
    output = ROOT / "results/private" / run_id
    output.mkdir(parents=True)
    manifest = {"run_id": run_id, "status": "preparing", "live_diagnosis_complete": False,
                "model": os.environ.get("DBOT_MODEL", "gpt-6-luna"),
                "reasoning_effort": os.environ.get("DBOT_REASONING_EFFORT", "none"),
                "embedding_model": os.environ.get("DBOT_EMBEDDING_MODEL", "text-embedding-ada-002"),
                "mode": "recorded_case_replay", "check_only": args.check_only}
    started = time.monotonic()
    started_wall_time = time.time()
    try:
        input_path, case_info = prepare_case(args.case, output)
        manifest.update(case_info)
        case_flags = ["--anomaly_file", str(input_path), "--config_file", "config_reproduction.yaml"]
        if not args.check_only:
            manifest["api_probe"] = probe_api()
            if not manifest["api_probe"]["ok"]:
                manifest["status"] = "blocked_api_access"
                print(json.dumps(manifest["api_probe"]))
                return 2
        runtime = prepare_runtime()
        env = os.environ.copy()
        env.update(DBOT_API_ONLY="1", DBOT_API_LOG=str(output / "api_calls.jsonl"),
                   DBOT_EMBEDDING_CORPUS=str(UPSTREAM_INDEX_RESULTS / "upstream-index-corpus.json"))
        commands = []
        if args.initialize_knowledge:
            commands.append([sys.executable, "init_database.py", "--recreate-vs"])
        entry = ROOT / ("experiments/environment_checks/check_runtime.py" if args.check_only
                        else "experiments/standalone_runs/run_diagnose_audited.py")
        commands.append([sys.executable, str(entry)] + case_flags)
        with (output / "console.log").open("w", encoding="utf-8") as log:
            for command in commands:
                log.write("COMMAND: " + json.dumps(command) + "\n")
                log.flush()
                result = subprocess.run(command, cwd=runtime, env=env, stdout=log,
                                        stderr=subprocess.STDOUT, timeout=args.timeout)
                if result.returncode:
                    manifest.update(status="failed", exit_code=result.returncode)
                    return result.returncode
        manifest["status"] = "runtime_check_passed" if args.check_only else "completed"
        if not args.check_only:
            reports = sorted((runtime / "alert_results" / manifest["model"]).glob("*.jsonl"),
                             key=lambda path: path.stat().st_mtime)
            reports = [path for path in reports if path.stat().st_mtime >= started_wall_time]
            if not reports:
                raise RuntimeError("The upstream entry point did not save a diagnosis report.")
            save_completed_diagnosis(reports[-1], output, manifest)
            retrieval_path = output / "retrieval_calls.jsonl"
            if retrieval_path.exists():
                retrieval = [json.loads(line) for line in retrieval_path.read_text().splitlines() if line.strip()]
                manifest["retrieval_hit_counts"] = [len(row["results"]) for row in retrieval]
            embedding_path = output / "embedding_api_calls.json"
            if embedding_path.exists():
                embedding = json.loads(embedding_path.read_text())
                manifest["embedding_api_calls"] = len(embedding)
                manifest["embedding_api_tokens"] = sum(
                    call.get("usage", {}).get("total_tokens", 0) for call in embedding)
        return 0
    except subprocess.TimeoutExpired:
        manifest["status"] = "timeout"
        return 3
    except Exception as error:
        manifest.update(status="failed", error_type=type(error).__name__, error=str(error))
        raise
    finally:
        manifest["elapsed_seconds"] = round(time.monotonic() - started, 3)
        write_run_status(output, manifest, args.status_file)
        print("Run artifacts:", output.relative_to(ROOT))
        print("Status:", manifest["status"])


if __name__ == "__main__":
    raise SystemExit(main())
