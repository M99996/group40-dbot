"""Run the action repair retest using the existing five-case workflow."""

import argparse
import json
from pathlib import Path
import sys


sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import workflow as flow
from analysis_report import assemble
from action_metrics import MAX_ATTEMPTS, METRIC_LABELS, inspect_case, metric_change


REFERENCE = "baseline-01"
SMOKE_NUMBER = 4
SMOKE_DIR = "02_smoke"
COMPARISON_DIR = "04_comparison"
REFERENCE_FILES = ("batch.json", "protocol.json", "score.json", "analysis-summary.json")


def file_hashes(directory, names):
    return {name: flow.digest(directory / name) for name in names}


def prepare_retest(name):
    reference = flow.batch_path(REFERENCE)
    hashes = file_hashes(reference, REFERENCE_FILES)
    reference_protocol = flow.read_json(reference / "protocol.json")
    protocol = flow.read_json(flow.DEFAULT_PROTOCOL)
    source_cases = [{key: value for key, value in case.items() if key != "input_sha256"}
                    for case in protocol["cases"]]
    comparison_sections = ("pilot_design", "fixed_runtime", "label_vocabulary", "label_rules",
                           "automatic_metrics", "evidence_review")
    if (source_cases != reference_protocol["cases"]
            or any(protocol[key] != reference_protocol[key] for key in comparison_sections)):
        raise ValueError("The current source cases, scoring, or runtime settings differ from baseline-01.")
    old_state = flow.read_json(reference / "batch.json")
    old_score = flow.read_json(reference / "score.json")
    if not old_state.get("scored_at") or old_score["protocol_sha256"] != hashes["protocol.json"]:
        raise ValueError("The reference batch does not have a valid saved score.")
    reference_index = old_state["index"]["saved_status_sha256"]
    if flow.existing_index()["saved_status_sha256"] != reference_index:
        raise ValueError("The current Ada index build record differs from baseline-01.")

    batch = flow.prepare(name)
    flow.require_command(
        flow.runner_command("-m", "unittest", "discover", "-s", "experiments/five_case_baseline/action_retry_retest",
                            "-p", "test_mcts_action_replay.py", "-v"),
        flow.invoke, log=batch / "01-action-replay-tests.log",
    )
    flow.write_new(batch / "retest.json", {
        "baseline_batch": REFERENCE, "baseline_sha256": hashes,
        "protocol_sha256": flow.digest(batch / "protocol.json"),
        "index_status_sha256": reference_index, "action_replay_tests_passed": True,
        "smoke_case": "testing_cases_4", "planned_full_cases": 5,
    })
    print(f"RETEST PREPARED: {batch.relative_to(flow.ROOT).as_posix()}")


def load_retest(value):
    batch = flow.batch_path(value)
    metadata_path = batch / "retest.json"
    if not metadata_path.is_file():
        raise ValueError("Retest preparation is incomplete. Check the logs from step 01.")
    metadata = flow.read_json(metadata_path)
    reference = flow.batch_path(REFERENCE)
    if file_hashes(reference, REFERENCE_FILES) != metadata["baseline_sha256"]:
        raise ValueError("A frozen baseline-01 reference file has changed.")
    protocol_path = batch / "protocol.json"
    expected = metadata.get("protocol_sha256", metadata["baseline_sha256"]["protocol.json"])
    if flow.digest(protocol_path) != expected:
        raise ValueError("The retest protocol differs from its frozen record.")
    return batch, reference, flow.read_json(protocol_path), metadata


def verify_live_setup(batch, metadata):
    flow.validate_batch(batch)
    if flow.existing_index()["saved_status_sha256"] != metadata["index_status_sha256"]:
        raise ValueError("The saved Ada index status changed after retest preparation.")


def write_analysis(directory, name, data, text):
    directory.mkdir(parents=True, exist_ok=True)
    outputs = {directory / name: json.dumps(data, indent=2) + "\n",
               directory / "analysis.txt": text}
    for path, content in outputs.items():
        if path.exists() and path.read_text(encoding="utf-8") != content:
            raise FileExistsError(f"{path.name} already records a different result in {directory.name}.")
    for path, content in outputs.items():
        if not path.exists():
            with path.open("x", encoding="utf-8") as stream:
                stream.write(content)
    print(f"ANALYSIS: {(directory / 'analysis.txt').relative_to(flow.ROOT).as_posix()}")


def measure_reference(reference):
    protocol = flow.read_json(reference / "protocol.json")
    rows = flow.read_json(reference / "analysis-summary.json")["cases"]
    archived = {row["case_id"]: row for row in rows}
    return [inspect_case(reference / f"case-{number}-status.json", case, protocol,
                         archived=archived[case["case_id"]])
            for number, case in enumerate(protocol["cases"], 1)]


def show(value):
    if value is None:
        return "n/a"
    return f"{value:,.3f}" if isinstance(value, float) else f"{value:,}"


def metric_lines(changes):
    lines = ["Measure | Baseline | Retest | Change (retest minus baseline)"]
    for key, values in changes.items():
        lines.append(f"{METRIC_LABELS[key]} | {show(values['baseline'])} | "
                     f"{show(values['retest'])} | {show(values['change'])}")
    return lines


def smoke_case(value):
    batch, reference, protocol, metadata = load_retest(value)
    directory = batch / SMOKE_DIR
    directory.mkdir(exist_ok=True)
    status_path = directory / "case-4-status.json"
    attempt_path = directory / "attempt.json"
    case = protocol["cases"][SMOKE_NUMBER - 1]
    if not status_path.exists():
        with flow.diagnosis_lock(batch):
            if attempt_path.exists():
                raise RuntimeError("Case 4 was already attempted without a status file. Inspect the saved attempt.")
            verify_live_setup(batch, metadata)
            flow.inspect_runtime(directory, protocol, flow.invoke, "02")
            flow.require_command(flow.compose("up", "-d", "--wait", "postgres"), flow.invoke)
            flow.write_new(attempt_path, {"case_id": case["case_id"], "started_at": flow.now()})
            exit_code = flow.invoke(flow.runner_command(
                "experiments/run_case.py", "--case", "/workspace/" + case["source_path"],
                "--status-file", flow.container_path(status_path),
            ))
            flow.write_new(directory / "runner-exit.json", {"exit_code": exit_code})
            if not status_path.exists():
                raise RuntimeError("The smoke run produced no status file. Inspect its runner exit record.")

    before = measure_reference(reference)[SMOKE_NUMBER - 1]
    after = inspect_case(status_path, case, protocol, verify_repair=True)
    issues = list(after["action_check_issues"])
    if after["status"] != "completed":
        issues.append("Case 4 did not finish with a saved diagnosis.")
    changes = metric_change(before["metrics"], after["metrics"])
    report = {"case_id": case["case_id"], "passed": not issues, "issues": issues,
              "max_logged_attempt": after["max_logged_attempt"], "run": after, "measures": changes}
    lines = [f"{batch.name} - case 4 smoke test", "",
             f"Outcome: {'PASS' if report['passed'] else 'CHECK REQUIRED'}",
             f"Run ID: {after['run_id']}", f"Status: {after['status']}",
             f"Highest attempt observed: {show(after['max_logged_attempt'])} of {MAX_ATTEMPTS} allowed.",
             "The check uses the saved diagnosis and action request sequence. Label agreement is scored in step 04.",
             "", *metric_lines(changes), ""]
    if issues:
        lines.extend("- " + issue for issue in issues)
    else:
        if not after["metrics"]["console_parse_retries"]:
            lines.append("This run did not exercise a correction retry.")
        if not after["metrics"]["ended_action_steps"]:
            lines.append("This run did not exhaust the attempt budget.")
    lines += ["", "Tool dispatches are recorded before tool execution. Retrieval hits indicate returned knowledge."]
    write_analysis(directory, "analysis-summary.json", report, "\n".join(lines) + "\n")
    if issues:
        raise RuntimeError("Case 4 smoke checks did not pass. See the saved smoke analysis.")


def run_full_retest(value):
    batch, _, _, metadata = load_retest(value)
    smoke = batch / SMOKE_DIR / "analysis-summary.json"
    if not smoke.is_file() or not flow.read_json(smoke)["passed"]:
        raise ValueError("Run step 02 and check the case 4 smoke result first.")
    verify_live_setup(batch, metadata)
    flow.run_cases(batch)
    state = flow.read_json(batch / "batch.json")
    if state["run_stage"] != "finished":
        raise RuntimeError(f"The full run stopped in state {state['run_stage']}. Check the batch status.")


def score_and_compare(value):
    batch, reference, protocol, metadata = load_retest(value)
    state = flow.read_json(batch / "batch.json")
    if state["run_stage"] not in {"finished", "interrupted", "blocked_api_access"}:
        raise ValueError("Run the five-case stage before scoring and comparing.")
    if not (batch / "score.json").is_file():
        flow.collect_and_score(batch)

    current = assemble(batch)
    old_score = flow.read_json(reference / "score.json")
    old_statuses = measure_reference(reference)
    rows = []
    for number, (case, before, old_label, new_label) in enumerate(
        zip(protocol["cases"], old_statuses, old_score["runs"], current["cases"]), 1,
    ):
        after = inspect_case(batch / f"case-{number}-status.json", case, protocol, verify_repair=True)
        rows.append({
            "case_id": case["case_id"], "baseline_status": before["status"], "retest_status": after["status"],
            "baseline_run_id": before["run_id"], "retest_run_id": after["run_id"],
            "measures": metric_change(before["metrics"], after["metrics"]),
            "reference_labels": new_label["reference_labels"], "baseline_labels": old_label["parsed_labels"],
            "retest_labels": new_label["parsed_labels"], "action_check_issues": after["action_check_issues"],
        })
    before_score, after_score = old_score["summaries"]["full_dbot"], current["summaries"]["full_dbot"]
    payload = {"baseline_batch": REFERENCE, "retest_batch": batch.name,
               "baseline_sha256": metadata["baseline_sha256"], "retest_score_sha256": flow.digest(batch / "score.json"),
               "baseline_scores": before_score, "retest_scores": after_score, "cases": rows}
    same_protocol = flow.digest(batch / "protocol.json") == metadata["baseline_sha256"]["protocol.json"]
    comparison_scope = ("Both batches use the same frozen cases and evaluation protocol." if same_protocol else
                        "Both batches use the same source cases and label rules. The retest uses an evidence-only input, "
                        "so the comparison also includes that input change.")
    lines = [f"Action retries - {REFERENCE} versus {batch.name}", "",
             comparison_scope,
             f"Completed: {before_score['statuses'].get('completed', 0)}/5 -> {after_score['statuses'].get('completed', 0)}/5.",
             f"Exact label agreement: {before_score['exact_set_accuracy']:.1%} -> {after_score['exact_set_accuracy']:.1%}.",
             f"Micro F1: {before_score['micro_f1']:.3f} -> {after_score['micro_f1']:.3f}.",
             "The separate case 4 smoke diagnosis is excluded from these five scores.", ""]
    for row in rows:
        lines += [f"{row['case_id']}: {row['baseline_status']} -> {row['retest_status']}", *metric_lines(row["measures"]),
                  f"Reference labels: {row['reference_labels']}",
                  f"Predicted labels: {row['baseline_labels']} -> {row['retest_labels']}"]
        if row["action_check_issues"]:
            lines.extend("- " + issue for issue in row["action_check_issues"])
        lines.append("")
    lines += ["Tool dispatch counts indicate logged attempts. Retrieval hits indicate returned knowledge.",
              "The legacy prefix check measures format only and can flag a fenced reply the repaired parser accepts.",
              "A value of n/a means evidence is unavailable. Failed and unrun cases remain in the score denominator.",
              "This comparison covers one run per case. Review the saved reports separately for evidence support."]
    write_analysis(batch / COMPARISON_DIR, "comparison.json", payload, "\n".join(lines) + "\n")


def cli(stage, description, *, prepare=False):
    parser = argparse.ArgumentParser(description=description)
    if prepare:
        parser.add_argument("--batch-name", default="action-retry-01", help="Name for a new retest batch.")
    else:
        parser.add_argument("--batch", required=True, help="Prepared retest batch name or path.")
    args = parser.parse_args()
    try:
        stage(args.batch_name if prepare else args.batch)
    except (OSError, RuntimeError, ValueError) as error:
        parser.exit(1, f"{error}\n")
