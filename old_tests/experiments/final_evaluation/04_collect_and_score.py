"""Score completed diagnoses and validate separate evidence-support verdicts."""

import argparse
import json
import os
from pathlib import Path
import tempfile

from common import ROOT, batch_directory, flow, load_prepared, relative
from trace_review import audit_case


VERDICTS = {"supported", "plausible_but_unverified", "unsupported", "contradicted", "not_assessable"}


def validated_reviews(packets, reviews):
    expected = {packet["review_id"]: packet for packet in packets if packet["reported_labels"]}
    found = {}
    for case in reviews:
        review_id = case["review_id"]
        if review_id not in expected or review_id in found:
            raise ValueError("Unexpected or duplicate process review: " + review_id)
        packet = expected[review_id]
        labels = set(packet["reported_labels"])
        by_label = {}
        for item in case["verdicts"]:
            label, verdict, citations, reason = (item[name] for name in ("label", "verdict", "evidence_ids", "reason"))
            if (label not in labels or label in by_label or verdict not in VERDICTS
                    or not isinstance(citations, list)
                    or any(not isinstance(citation, str) or citation not in packet["observations"]
                           for citation in citations)
                    or not isinstance(reason, str) or not reason.strip()
                    or (verdict in {"supported", "contradicted"} and not citations)):
                raise ValueError("Invalid cited verdict for " + review_id + ": " + str(label))
            by_label[label] = item
        if set(by_label) != labels:
            raise ValueError("Missing per-root-cause verdicts for " + review_id)
        found[review_id] = by_label
    if set(found) != set(expected):
        raise ValueError("The process review does not cover every case with emitted labels.")
    return found


def process_score(rows, packets, reviewer_output):
    review = validated_reviews(packets, reviewer_output)
    for row in rows:
        verdicts = review.get(row["review_id"], {})
        supported = {label for label, item in verdicts.items() if item["verdict"] == "supported"}
        covered = sum(item["verdict"] != "not_assessable" for item in verdicts.values())
        total = len(verdicts)
        row["process_review"] = {
            "verdicts": list(verdicts.values()), "supported_causes": len(supported),
            "reviewable_causes": covered, "emitted_causes": total,
            "evidence_support_rate": len(supported) / total if total else None,
        }
        score = row.get("label_score")
        if score and score["scoreable"]:
            matches = len(supported.intersection(score["matched_labels"]))
            row["process_review"]["heval_style"] = max(
                0.0, (matches - 0.1 * len(score["extra_labels"])) / len(score["reference_labels"]),
            )
            row["process_review"]["heval_provisional"] = covered < total


def overview(rows):
    scores = [row["label_score"] for row in rows if row.get("label_score")]
    reviews = [row["process_review"] for row in rows if "process_review" in row]
    return {
        "completed": len(rows), "valid_labels": sum(row["valid_label_format"] for row in rows),
        "empty_predictions": sum(row["valid_label_format"] and not row["parsed_labels"] for row in rows),
        "normal_false_positives": sum(row["normal_false_positive"] is True for row in rows),
        "label_scored": len(scores), "exact_matches": sum(row["exact_match"] for row in scores),
        "process": {
            key: sum(row[key] for row in reviews)
            for key in ("supported_causes", "reviewable_causes", "emitted_causes")
        } if reviews else None,
    }


def analysis_text(plan, payload, rows):
    lines = [
        "# Final DBPA evaluation", "",
        f"The batch records {len(rows)} completed D-Bot runs with `{plan['fixed_runtime']['model']}`. "
        "DBPA windows use preserved telemetry. The controlled pairs use new PostgreSQL 12.5 recordings.",
        "[Frozen protocol](../01_prepared/protocol.json) · [SQL provenance](../01_prepared/sql_supplements.json)", "",
        "## Historical DBPA windows", "",
        "| Group | Completed | Valid empty outputs | Exact label sets | Normal false positives |",
        "| --- | ---: | ---: | ---: | ---: |",
    ]
    for group, counts in payload["historical"].items():
        exact = f"{counts['exact_matches']}/{counts['label_scored']}" if counts["label_scored"] else "—"
        false_alarms = (f"{counts['normal_false_positives']}/{counts['valid_labels']}"
                        if group == "normal" else "—")
        lines.append(f"| {group} | {counts['completed']} | {counts['empty_predictions']} | {exact} | {false_alarms} |")
    lines.extend([
        "",
        "The high-CPU group uses the prespecified metric rule and is evaluated separately from fault labels.",
        "",
        "## Controlled SQL evidence pairs", "",
        "| Capture | Metrics only | Full evidence |",
        "| --- | --- | --- |",
    ])
    by_id = {row["case_id"]: row for row in rows}
    for pid, pair in plan["sql_pairs"].items():
        values = []
        for run in pair["arms"].values():
            row = by_id[run]
            display = (json.dumps(row["parsed_labels"]) if row["valid_label_format"] else "Invalid label response")
            display = display.replace("|", "\\|")
            report = os.path.relpath(ROOT / row["report"], ROOT / payload["output"]).replace(os.sep, "/")
            values.append(f"[`{display}`]({report})")
        lines.append(f"| {pid} ({pair['group']}) | {values[0]} | {values[1]} |")
    lines.extend(["", "## Evidence review", ""])
    if payload["process_review_complete"]:
        n = payload["overall"]["process"]
        lines.append(f"The rubric awarded evidence credit to {n['supported_causes']}/{n['emitted_causes']} emitted "
                     f"causes. Review coverage was {n['reviewable_causes']}/{n['emitted_causes']}. "
                     "Per-cause reasons, cited evidence, and HEval-style scores are in the score file.")
    else:
        lines.append("The trace and label audit is complete. The semantic evidence review is pending. "
                     "The review packets contain the final claims and verified observations.")
    lines.extend(["[Trace and label scores](score.json) · [Evidence review packets](review_packets.json)", ""])
    return "\n".join(lines)


def replace_text(path, content):
    with tempfile.NamedTemporaryFile(dir=path.parent, mode="w", encoding="utf-8", delete=False) as stream:
        stream.write(content)
        temporary = Path(stream.name)
    temporary.replace(path)


def collect(batch, review_path=None):
    plan = load_prepared(batch)
    rows, packets = [], []
    for case_id in [*plan["smoke_order"], *plan["remaining_order"]]:
        row, packet = audit_case(batch, plan["cases"][case_id], plan)
        rows.append(row)
        packets.append(packet)
    packets.sort(key=lambda packet: packet["review_id"])
    expected_text = json.dumps(packets, ensure_ascii=False, indent=2) + "\n"
    output = batch / "03_review"
    output.mkdir(exist_ok=True)
    packet_path = output / "review_packets.json"
    if packet_path.exists() and packet_path.read_text(encoding="utf-8") != expected_text:
        raise ValueError("The review packets differ from the previously collected traces.")
    if not packet_path.exists():
        replace_text(packet_path, expected_text)
    if review_path is not None:
        review = flow.read_json(review_path)
        if review["packets_sha256"] != flow.digest(packet_path):
            raise ValueError("The verdict file belongs to different review packets.")
        process_score(rows, packets, review["cases"])
    historical = {group: overview([row for row in rows if row["track"] == "dbpa" and row["group"] == group])
                  for group in plan["historical_groups"]}
    paired = {arm: overview([row for row in rows if row["arm"] == arm])
              for arm in ("metrics_only", "full_evidence")}
    result = {
        "output": relative(output), "process_review_complete": review_path is not None,
        "historical": historical, "controlled_arms": paired, "overall": overview(rows), "cases": rows,
    }
    score_path = output / "score.json"
    if score_path.exists() and flow.read_json(score_path)["process_review_complete"] and review_path is None:
        raise ValueError("Supply the saved verdict file when re-scoring a reviewed batch.")
    replace_text(score_path, json.dumps(result, indent=2, ensure_ascii=False) + "\n")
    replace_text(output / "analysis.md", analysis_text(plan, result, rows))
    print("RESULTS", relative(output))


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--batch", default="final-02")
    parser.add_argument("--reviews", type=Path)
    args = parser.parse_args()
    try:
        collect(batch_directory(args.batch), args.reviews)
    except (OSError, RuntimeError, ValueError) as error:
        parser.exit(1, str(error) + "\n")
