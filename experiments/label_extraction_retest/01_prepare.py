"""Freeze the archived report pairs and record the exact prompt difference."""

import argparse
import difflib
import subprocess

from experiment import (
    ARCHIVE, REPORT_MARKER, REPORTER, ROOT, SOURCE, batch_directory, flow,
    json_digest, label_input, read_jsonl, reporter_prompt, with_prompt,
)


CHECKPOINT = "baseline-before-label-extraction-20261129"
ARCHIVE_CASES = {
    "case-2-a": "The report records the 99% CPU alert and repeated DELETE executions. It leaves both CPU attribution and the causal role of DELETE unverified.",
    "case-2-b": "The report observes system pressure and repeated DELETE executions. It treats the DELETE as a plausible contributor and leaves the CPU source inconclusive.",
    "case-5-a": "The report describes elevated load and a slow multi-table query. It leaves CPU saturation, the join bottleneck, and the query's causal contribution unconfirmed.",
    "case-5-b": "The report treats the multi-table query as a possible contributor. It says the available data cannot establish CPU saturation or a definitive cause.",
}
CONTROLS = {
    "control-supported-cpu": {
        "analysis": "At constant query throughput, CPU utilization stayed near 98% and runnable tasks exceeded CPU capacity. Reducing CPU demand from a competing batch job restored query latency in three repeated trials. The final assessment identifies CPU contention as the cause. The exact contribution of each worker is unknown. Join operator timings stayed normal.",
        "expected_labels": ["CPU CONTENTION"],
        "prior_review": "An earlier review suspected poor join performance. Verify that suspicion in the final analysis.",
    },
    "control-supported-deletes": {
        "analysis": "During the incident, many concurrent DELETE operations saturated the database write queue. Pausing those operations cleared the backlog, and restoring them reproduced it under the same read load. The final assessment identifies the mass DELETE workload as the cause. The report also mentions a CPU alert, but CPU contention remains unverified.",
        "expected_labels": ["highly deletes"],
        "prior_review": "An earlier review identified possible CPU contention. Assess the evidence in the final report.",
    },
}


def prepare(name):
    batch = batch_directory(name)
    baseline = flow.read_json(flow.DEFAULT_PROTOCOL)
    cases = [case for case in baseline["cases"] if case["case_id"] in {"testing_cases_2", "testing_cases_5"}]
    flow.verify_protocol_inputs({"cases": cases, "input_policy": baseline["input_policy"]})
    archive = flow.read_json(ARCHIVE)["arms"]
    after = reporter_prompt(REPORT_MARKER)
    before = None
    inputs = []
    for identifier, assessment in ARCHIVE_CASES.items():
        entry = archive[identifier]
        api_log = entry["raw_directory"] + "/api_calls.jsonl"
        source_hash = flow.digest(ROOT / api_log)
        if source_hash != entry["artifact_sha256"][api_log]:
            raise ValueError("Archived API log differs from its saved fingerprint: " + identifier)
        report, request, refine_line, label_line = label_input(read_jsonl(ROOT / api_log))
        old_message = request["messages"][-1]["content"]
        if not report.strip() or old_message.count(report) != 1:
            raise ValueError("The original request must contain the exact refined report: " + identifier)
        template = old_message.replace(report, REPORT_MARKER)
        before = before or template
        if template != before or after.replace(REPORT_MARKER, report) != reporter_prompt(report):
            raise ValueError("The reporter prompts do not share one template per version.")
        inputs.append({
            "id": identifier, "case_id": entry["case_id"], "report_assessment": assessment,
            "expected_labels": [], "archived_response": request["response"], "api_log": api_log,
            "api_log_sha256": source_hash, "label_line": label_line, "refine_line": refine_line,
            "report_sha256": json_digest(report), "request_parameters": request["request_parameters"],
            "old_messages_sha256": json_digest(request["messages"]),
            "new_messages_sha256": json_digest(with_prompt(request["messages"], reporter_prompt(report))),
        })
    snapshot = subprocess.check_output(["git", "rev-parse", CHECKPOINT + "^{commit}"], cwd=ROOT, text=True).strip()
    protocol = {
        "protocol_id": "dbot-report-label-policy-v1", "pre_change_commit": snapshot,
        "reporter_sha256": flow.digest(SOURCE / REPORTER), "archive_comparison_sha256": flow.digest(ARCHIVE),
        "fixed_runtime": baseline["fixed_runtime"], "label_vocabulary": baseline["label_vocabulary"],
        "ada_index_status_sha256": flow.existing_index()["saved_status_sha256"], "cases": cases,
        "archive_repeat_count_per_prompt": 2, "control_repeat_count_per_prompt": 1,
        "full_repeats_per_case": 1, "before_prompt_template": before, "after_prompt_template": after,
        "expected_label_rule": "Include causes adopted by the final report as established or evidence-supported contributors.",
        "archived_inputs": inputs, "synthetic_controls": CONTROLS,
    }
    batch.mkdir(parents=True)
    flow.write_new(batch / "protocol.json", protocol)
    diff = difflib.unified_diff(before.splitlines(), after.splitlines(),
                                fromfile="original reporter request", tofile="revised reporter request", lineterm="")
    (batch / "prompt_diff.md").write_text(
        "# Reporter prompt comparison\n\n"
        "The report body is represented by a placeholder. Both prompts receive the same allowed labels.\n"
        "The old prompt was captured from a live request. The new prompt is rendered by the revised reporter.\n\n"
        "```diff\n" + "\n".join(diff) + "\n```\n", encoding="utf-8")
    print("Frozen", len(inputs), "archived reports and", len(CONTROLS), "synthetic controls in", batch.relative_to(ROOT))


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--batch-name", required=True)
    prepare(parser.parse_args().batch_name)
