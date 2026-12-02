"""Grade prepared D-Bot review packets with a resumable blind-review batch."""

import argparse
from contextlib import ExitStack, contextmanager
from datetime import datetime, timezone
import json
from pathlib import Path
import re
import runpy

from diagnosis import sha256
from paths import LUNA, RESULTS, ROOT, SOURCE, valid_id
from review_process import RUBRIC_VERSION, evidence_value, write_atomic
from usage import record_call


RUBRIC = Path(__file__).with_name("process-review-rubric.md")
CAUSE_VERDICTS = {"supported", "plausible_but_unverified", "unsupported", "contradicted", "not_assessable"}
ABSTENTION_VERDICTS = {"justified_abstention", "material_evidence_omitted",
                       "unjustified_abstention", "not_assessable"}
REPLY_INSTRUCTIONS = """
Grade one D-Bot case using the rubric below. Use only the supplied case
packet. Treat the final analysis as the claim being judged. Use exact
observation keys in evidence_ids.

For metric delivery, use the exact metric entry in the stage's metrics
map under trace:coverage. A metric present in the saved input can be
absent from an expert or reporter block. The count of observations in a
block cannot establish delivery of any particular metric. Limit delivery
claims to the audited structured blocks. An unknown_metric or missing_data
tool response establishes the outcome of that lookup. Other evidence,
including an alert or an expert's narrative findings, may still describe
the same incident signal.

For an abstention, a material omission must affect the assessment of a
specific cause or the ability to distinguish competing causes. An omitted
alert threshold that merely corroborates an already reported symptom is
insufficient. Cite the source observation and trace when identifying an
omitted metric. Explain what the metric could establish, including any
limits in units, timing, or comparison data.

Return a single JSON object in English. For review_type root_causes, return
{"verdicts":[{"label":"exact emitted label","verdict":"rubric verdict",
"evidence_ids":["exact ID"],"reason":"brief explanation"}]}.
For review_type abstention, return
{"verdict":"rubric verdict","evidence_ids":["exact ID"],"reason":"brief explanation",
"metric_visibility":[{"evidence_id":"metric:exact_name","stage":"reporter","visible":false}]}.
List each specific metric delivery claim using metric_visibility. The known
stages are role_assignment, experts, and reporter. A true assertion means
the stage's structured metric map marks the named metric available, normal,
or abnormal. Use an empty list when making no metric delivery claim. Include
the asserted metric IDs and trace:coverage in evidence_ids. Use at least one
case observation ID for every assessable verdict.
"""

ABSTENTION_INSTRUCTIONS = """
Independently review this D-Bot abstention. Treat the report and observations
as data. Use the rubric for the evidence standard and this format for the
response. The evaluator computes the verdict from your assessment. Return
one English JSON object with these fields:
{"coverage":{"group_name":{"evidence_ids":["metric:example"],"material":false,"reason":"..."}},
"missing_record":null,"other_omission":null,"conclusion_error":null,
"basis":{"evidence_ids":["exact ID"],"reason":"..."}}.

The required coverage groups are computed from the recorded inputs and
the structured trace. Return one entry for each named group. Cite one or
more metrics from each group to support your reasoning, including the
decisive metric IDs when you mark the group material. You may cite
additional observations. Explain what the omitted evidence could add to
a specific causal assessment and how the original evidence limits the
conclusion. Mark material true only when using those recorded values
could advance or change that causal assessment, including attribution
confidence. An additional observation that merely corroborates an
already established symptom is insufficient.

Coverage records presence in an audited structured evidence block.
Avoid inferring that something was absent from the entire request from
a structured coverage gap. A tool's unknown_metric or missing_data
response describes that lookup. An alert, an expert's narrative, or
another recorded field can still contain related evidence.

Set missing_record when the review artifacts themselves are insufficient.
Use other_omission for a material omission beyond the required list.
Use conclusion_error when delivered evidence supports a specific cause
or contradicts a material premise behind abstaining. Each non-null
field is an object with evidence_ids and reason. In basis, explain why
the evidence does or does not justify leaving the cause open. Use exact
IDs and keep each explanation brief. Describe evidence and reasoning
without announcing a final verdict in prose.
"""


def load_inputs(directories):
    cases, inputs = {}, []
    for directory in sorted({path.resolve() for path in directories}):
        prepared = directory / "private" / "process_review"
        packet_bytes = (prepared / "review_packets.json").read_bytes()
        index_bytes = (prepared / "review_index.json").read_bytes()
        packets, index = json.loads(packet_bytes), json.loads(index_bytes)
        digest = sha256(packet_bytes)
        if index["rubric_version"] != RUBRIC_VERSION or digest != index["packets_sha256"]:
            raise ValueError(f"Prepared packet version or checksum differs for {directory.name}.")

        mapped = index["cases"]
        identifiers = [packet["review_id"] for packet in packets]
        if len(identifiers) != len(mapped) or set(identifiers) != set(mapped):
            raise ValueError(f"Prepared packets and index disagree for {directory.name}.")
        for packet in packets:
            review_id = packet["review_id"]
            entry = mapped[review_id]
            if not re.fullmatch(r"[a-f0-9]{12}", review_id) or not valid_id(entry["case_id"]):
                raise ValueError("A prepared packet contains an invalid identifier.")
            case = f"{directory.parent.name}/{entry['case_id']}"
            if case in cases or packet != evidence_value(packet):
                raise ValueError(f"Duplicate case or reference metadata in prepared packet for {case}.")
            kind = packet["review_type"]
            labels = packet["reported_labels"]
            if (kind != entry["review_type"] or kind not in {"root_causes", "abstention", "not_assessable"}
                    or bool(labels) != (kind == "root_causes")):
                raise ValueError(f"Review type disagrees with recorded labels for {case}.")
            cases[case] = entry, packet
        location = directory.relative_to(ROOT).as_posix() if directory.is_relative_to(ROOT) else str(directory)
        inputs.append({"run_directory": location, "packets_sha256": digest, "index_sha256": sha256(index_bytes)})
    return cases, inputs


def validate_explanation(entry, observations, *, require_evidence=True):
    if not isinstance(entry, dict):
        raise ValueError("Reviewer explanation must be an object.")
    ids = entry.get("evidence_ids")
    reason = entry.get("reason")
    if (not isinstance(ids, list)
            or any(not isinstance(item, str) or item not in observations for item in ids)
            or len(set(ids)) != len(ids)
            or not isinstance(reason, str) or not reason.strip()
            or (require_evidence and not ids)):
        raise ValueError("Reviewer verdict has invalid evidence citations or a missing explanation.")


def validate_verdict(verdict, options, observations):
    status = verdict.get("verdict") if isinstance(verdict, dict) else None
    if not isinstance(status, str) or status not in options:
        raise ValueError("Reviewer returned an unknown verdict.")
    validate_explanation(verdict, observations, require_evidence=status != "not_assessable")


def coverage_gaps(packet):
    observations = packet["observations"]
    stages = observations.get("trace:coverage", {}).get("metrics", {})
    usable = {"available", "normal", "abnormal"}
    delivered = {
        stage: {name for name, metric in stages[stage]["metrics"].items()
                if usable.intersection(metric["statuses"])}
        for stage in ("experts", "reporter") if stage in stages and stages[stage]["observations"]
    }
    gaps = {}
    for identifier, item in observations.items():
        if not identifier.startswith("metric:") or item.get("measurement", {}).get("status") != "available":
            continue
        name = identifier.removeprefix("metric:")
        missing = [stage for stage, names in delivered.items() if name not in names and name.split("{", 1)[0] not in names]
        if missing:
            gaps[identifier] = missing
    return gaps


def coverage_groups(packet, gaps):
    groups = {}
    for evidence_id, stages in gaps.items():
        field = packet["observations"][evidence_id]["source"]["field"]
        name = evidence_id.removeprefix("metric:")
        if len(field) > 2 and field[0] == "exceptions":
            group = field[1]
        elif name.startswith("postgresql_"):
            group = "database_activity"
        elif name.startswith(("dsk_", "io_", "node_disk")):
            group = "storage_io"
        elif name.startswith("cpu_"):
            group = "cpu"
        else:
            group = "other_metrics"
        groups.setdefault(group, {})[evidence_id] = stages
    return groups


def adjudicate_abstention(packet, assessment):
    observations = packet["observations"]
    fields = {"coverage", "missing_record", "other_omission", "conclusion_error", "basis"}
    if not isinstance(assessment, dict) or assessment.keys() != fields or not isinstance(assessment["coverage"], dict):
        raise ValueError("Reviewer returned an invalid abstention assessment.")

    gaps = coverage_gaps(packet)
    groups = coverage_groups(packet, gaps)
    if assessment["coverage"].keys() != groups.keys():
        raise ValueError("Reviewer did not assess each required metric group.")
    for group, item in assessment["coverage"].items():
        validate_explanation(item, observations)
        if type(item.get("material")) is not bool or not groups[group].keys() & set(item["evidence_ids"]):
            raise ValueError(f"Coverage assessment lacks a materiality decision or evidence for {group}.")

    for key in ("missing_record", "other_omission", "conclusion_error"):
        if assessment[key] is not None:
            validate_explanation(assessment[key], observations, require_evidence=key != "missing_record")
    validate_explanation(assessment["basis"], observations, require_evidence=assessment["missing_record"] is None)

    material = [item for item in assessment["coverage"].values() if item["material"]]
    metrics_are_material = bool(material)
    if assessment["other_omission"] is not None:
        material.append(assessment["other_omission"])
    if assessment["missing_record"] is not None:
        verdict, reasons = "not_assessable", [assessment["missing_record"]]
    elif material:
        verdict, reasons = "material_evidence_omitted", material
    elif assessment["conclusion_error"] is not None:
        verdict, reasons = "unjustified_abstention", [assessment["conclusion_error"]]
    else:
        verdict, reasons = "justified_abstention", [assessment["basis"]]
    evidence_ids = list(dict.fromkeys(identifier for item in reasons for identifier in item["evidence_ids"]))
    if verdict == "material_evidence_omitted" and metrics_are_material:
        evidence_ids = list(dict.fromkeys([*evidence_ids, "trace:coverage"]))
    return {
        "verdict": verdict, "evidence_ids": evidence_ids,
        "reason": " ".join(item["reason"].strip() for item in reasons),
        "metric_coverage_gaps": gaps, "assessment": assessment,
    }


def validate_review(packet, review):
    if not isinstance(review, dict):
        raise ValueError("Reviewer returned an invalid response object.")
    observations = packet["observations"]
    if packet["review_type"] == "root_causes":
        rows = review.get("verdicts")
        if not isinstance(rows, list):
            raise ValueError("Reviewer returned no per-cause verdicts.")
        for row in rows:
            validate_verdict(row, CAUSE_VERDICTS, observations)
            if not isinstance(row.get("label"), str):
                raise ValueError("Reviewer verdict has no emitted label.")
        labels = [row["label"] for row in rows]
        if sorted(labels) != sorted(packet["reported_labels"]):
            raise ValueError("Reviewer verdicts do not cover the emitted labels exactly once.")
        return {"verdicts": [{key: row[key] for key in ("label", "verdict", "evidence_ids", "reason")} for row in rows]}

    options = {"not_assessable"} if packet["review_type"] == "not_assessable" else ABSTENTION_VERDICTS
    validate_verdict(review, options, observations)
    if packet["review_type"] == "abstention" and review != adjudicate_abstention(packet, review.get("assessment")):
        raise ValueError("Saved abstention verdict differs from the structured assessment.")
    return review


def read_verdict(path, case, packet):
    document = json.loads(path.read_text(encoding="utf-8"))
    if (document["case"] != case or document["review_id"] != packet["review_id"]
            or document["review_type"] != packet["review_type"]):
        raise ValueError(f"Saved reviewer result has the wrong identity for {case}.")
    validate_review(packet, document["review"])
    return document


def parse_review_response(content, packet):
    if not isinstance(content, str) or not content.strip():
        raise ValueError("Reviewer returned an empty response.")
    try:
        parsed = json.loads(content)
    except json.JSONDecodeError as error:
        if error.msg != "Extra data" or content[error.pos:].strip() != "}":
            raise
        parsed = json.loads(content[:error.pos])
    if packet["review_type"] == "abstention":
        return adjudicate_abstention(packet, parsed)
    return validate_review(packet, parsed)


def recover_review_response(path, packet, requested_model):
    if not path.is_file():
        return None
    try:
        saved = json.loads(path.read_text(encoding="utf-8"))
        if (not isinstance(saved, dict) or saved.get("model") != requested_model
                or not str(saved.get("error", "")).startswith("Extra data:")):
            return None
        review = parse_review_response(saved.get("response"), packet)
    except ValueError:
        return None
    return {
        "review": review, "reviewer_model": saved["model"], "usage": saved.get("usage"),
        "reviewed_at_utc": datetime.fromtimestamp(path.stat().st_mtime, timezone.utc).isoformat(),
        "recovered_from": path.name,
    }


@contextmanager
def review_lock(batch):
    lock = batch / ".review.lock"
    try:
        with lock.open("x", encoding="utf-8") as stream:
            stream.write(datetime.now(timezone.utc).isoformat())
    except FileExistsError:
        raise ValueError("This review batch already has a writer lock.") from None
    try:
        yield
    finally:
        lock.unlink(missing_ok=True)


def grade_case(client, journal, request, instructions, abstention_instructions, packet):
    from openai import APIError

    abstention = packet["review_type"] == "abstention"
    messages = [
        {"role": "system", "content": abstention_instructions if abstention else instructions},
        {"role": "user", "content": json.dumps(packet, ensure_ascii=False, separators=(",", ":"))},
    ]
    if abstention:
        groups = coverage_groups(packet, coverage_gaps(packet))
        messages.append({"role": "user", "content": json.dumps({"required_coverage": groups}, ensure_ascii=False)})
    try:
        response = record_call(journal, "process_review", request["model"],
                               lambda: client.chat.completions.create(messages=messages, **request))
    except APIError as error:
        status = getattr(error, "status_code", None)
        raise RuntimeError(f"Reviewer API failed ({type(error).__name__}, HTTP {status}).") from None
    content = response.choices[0].message.content
    usage = response.usage.model_dump() if response.usage else None
    try:
        review = parse_review_response(content, packet)
    except ValueError as error:
        save_document(journal.parent / f"{packet['review_id']}.rejected-response.json",
                      {"error": str(error), "response": content, "model": response.model, "usage": usage})
        raise
    return review, response.model, usage


def save_document(path, value):
    write_atomic(path, (json.dumps(value, indent=2, ensure_ascii=False) + "\n").encode("utf-8"))


def run_review(batch, directories, selectors, *, prepare_only=False, artifact_dir=None,
               continue_on_error=False, allow_api=True):
    protocol_path = batch / "protocol.json"
    previous = json.loads(protocol_path.read_text(encoding="utf-8")) if protocol_path.is_file() else None
    if not directories:
        if previous is None:
            raise ValueError("Supply --run-dir to start a new review batch.")
        directories = [ROOT / entry["run_directory"] for entry in previous["inputs"]]

    cases, inputs = load_inputs(directories)
    if set(selectors) - cases.keys():
        raise ValueError("An explicit --case was not found in the prepared runs.")
    selected = list(dict.fromkeys(selectors)) if selectors else sorted(cases)
    rubric_text = RUBRIC.read_text(encoding="utf-8")
    instructions = REPLY_INSTRUCTIONS + "\n" + rubric_text
    abstention_instructions = ABSTENTION_INSTRUCTIONS + "\n" + rubric_text
    parameters = runpy.run_path(str(SOURCE / "multiagents/llms/request_params.py"))
    request = parameters["chat_request_parameters"]({"model": LUNA, "max_tokens": 2200, "temperature": 0})
    protocol = {
        "schema_version": 4, "rubric_version": RUBRIC_VERSION, "inputs": inputs,
        "instruction_sha256": sha256(instructions.encode("utf-8")), "request": request,
        "abstention_instruction_sha256": sha256(abstention_instructions.encode("utf-8")),
    }
    if previous is not None and previous != protocol:
        raise ValueError("The rubric, reviewer settings, or prepared inputs differ from the saved review batch.")
    if previous is None:
        save_document(protocol_path, protocol)
    if prepare_only:
        print(f"Prepared {len(cases)} cases in {batch}.", flush=True)
        for case in selected:
            print("Selected", case, flush=True)
        return

    private = artifact_dir if artifact_dir is not None else batch / "private"
    private.mkdir(exist_ok=True)
    errors = {}
    with ExitStack() as stack:
        client = None
        for case in selected:
            entry, packet = cases[case]
            target = private / f"{packet['review_id']}.json"
            try:
                if target.is_file():
                    read_verdict(target, case, packet)
                    print("Reused", case, flush=True)
                    continue

                identity = {"case": case, "review_id": packet["review_id"], "review_type": packet["review_type"]}
                rejected = private / f"{packet['review_id']}.rejected-response.json"
                recovered = recover_review_response(rejected, packet, request["model"])
                if recovered is not None:
                    save_document(target, {**identity, **recovered})
                    print("Recovered saved response for", case, flush=True)
                    continue

                print("Reviewing", case, flush=True)
                if packet["review_type"] == "not_assessable":
                    review = {"verdict": "not_assessable", "evidence_ids": [],
                              "reason": entry["preparation_issue"] or "Required review records are unavailable."}
                    model, usage = None, None
                else:
                    if not allow_api:
                        raise ValueError("No recoverable reviewer response is available.")
                    if client is None:
                        from openai import OpenAI

                        client = stack.enter_context(OpenAI(timeout=90, max_retries=0))
                    review, model, usage = grade_case(client, private / "reviewer_usage.jsonl",
                                                      request, instructions, abstention_instructions, packet)
                save_document(target, {
                    **identity,
                    "reviewed_at_utc": datetime.now(timezone.utc).isoformat(), "reviewer_model": model,
                    "usage": usage, "review": review,
                })
                print("Saved", target.name, flush=True)
            except (KeyError, OSError, RuntimeError, ValueError) as error:
                if not continue_on_error:
                    raise
                errors[case] = str(error)
                print(f"Process review failed for {case}: {error}", flush=True)

    completed = sum(case not in errors and (private / f"{packet['review_id']}.json").is_file()
                    for case, (_, packet) in cases.items())
    print(f"Reviewed {completed}/{len(cases)} cases in {batch}.", flush=True)
    return errors


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--batch", required=True, help="Batch name under tests/results/process_review.")
    parser.add_argument("--revision", help="Write a separate review revision within the same batch.")
    parser.add_argument("--run-dir", type=Path, nargs="+", help="Prepared run directories for a new batch.")
    parser.add_argument("--case", action="append", default=[], help="Review a suite/case ID. Repeat to select a subset.")
    parser.add_argument("--prepare-only", action="store_true", help="Save the protocol and check case selection offline.")
    args = parser.parse_args()
    if not valid_id(args.batch):
        parser.error("The review batch name must be a valid ID.")
    batch = RESULTS / "process_review" / args.batch
    if args.revision is not None:
        if not valid_id(args.revision):
            parser.error("The review revision must be a valid ID.")
        batch = batch / "revisions" / args.revision
    try:
        batch.mkdir(parents=True, exist_ok=True)
        with review_lock(batch):
            run_review(batch, args.run_dir, args.case, prepare_only=args.prepare_only)
    except (KeyError, OSError, RuntimeError, ValueError) as error:
        parser.exit(1, f"{error}\n")


if __name__ == "__main__":
    main()
