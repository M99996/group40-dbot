"""Build an English analysis from saved records and existing offline evaluators."""

from collections import Counter
from html.parser import HTMLParser
import json
from pathlib import Path
import re


VERSION = "five-case-analysis-v1"
# The evidence-only scorer can still recompute the archived v1 predictions and scores.
V1_SCORER_SHA256 = "dbcc09c3abdac0d8610474c8860bbf731d37e9821e196d71d313c550877222fb"


class PlainText(HTMLParser):
    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.parts = []

    def handle_starttag(self, tag, attrs):
        if tag in {"br", "p", "div", "li"}:
            self.parts.append("\n")

    def handle_data(self, data):
        self.parts.append(data)


def plain_text(value):
    parser = PlainText()
    parser.feed(value)
    return "".join(parser.parts).strip()


def prefix_matches(response):
    text = re.sub(r"\n+", "\n", response.strip())
    breaks = list(re.finditer(r"\n|\\n", text))
    if len(breaks) < 2:
        return False
    parts = [text[:breaks[0].start()], text[breaks[0].end():breaks[1].start()],
             text[breaks[1].end():]]
    return (parts[0].lower().startswith("thought") and parts[1].lower().startswith("action")
            and parts[2].lower().startswith("action input"))


def load_jsonl(path):
    if not path.exists():
        return []
    return [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines() if line.strip()]


def assemble(value):
    import workflow as flow

    batch = flow.batch_path(value)
    state = flow.read_json(batch / "batch.json")
    protocol = flow.read_json(batch / "protocol.json")
    score = flow.read_json(batch / "score.json")
    predictions = flow.read_json(batch / "predictions.json")
    if not state.get("prepared") or not state.get("scored_at"):
        raise ValueError("The batch must already be prepared and scored.")
    protocol_hash = flow.digest(batch / "protocol.json")
    if state["protocol_sha256"] != protocol_hash or score["protocol_sha256"] != protocol_hash:
        raise ValueError("Frozen protocol hash mismatch.")
    if score["predictions_sha256"] != flow.digest(batch / "predictions.json"):
        raise ValueError("Saved predictions hash mismatch.")
    flow.verify_protocol_inputs(protocol)
    scorer = flow.ROOT / "experiments/evaluate_offline.py"
    scorer_hash = flow.digest(scorer)
    frozen_scorer = state["source_sha256"].get("experiments/evaluate_offline.py")
    legacy_scorer = protocol["protocol_id"] == "dbot-five-case-dev-v1" and frozen_scorer == V1_SCORER_SHA256
    if frozen_scorer and scorer_hash != frozen_scorer and not legacy_scorer:
        raise ValueError("The scorer implementation differs from the frozen run.")
    reproduced = flow.evaluate_records(predictions, protocol)
    if reproduced["summaries"] != score["summaries"] or reproduced["runs"] != score["runs"]:
        raise ValueError("Saved scores do not reproduce under the frozen protocol.")
    collected = flow.collect_records(batch, protocol)
    if len(predictions) != len(protocol["cases"]) or len(collected) != len(protocol["cases"]):
        raise ValueError("The batch must contain one collected record for each planned case.")
    for saved, current in zip(predictions, collected):
        if any(saved.get(key) != value for key, value in current.items()):
            raise ValueError("Saved prediction differs from raw artifacts: " + current["case_id"])
    evidence = {}
    def remember(path):
        if path.is_file():
            evidence[path.relative_to(flow.ROOT).as_posix()] = flow.digest(path)
    for name in ["batch.json", "protocol.json", "predictions.json", "score.json"]:
        remember(batch / name)
    rows = []
    for index, (prediction, scored, case) in enumerate(zip(predictions, score["runs"], protocol["cases"]), 1):
        if prediction["case_id"] != case["case_id"] or scored["case_id"] != case["case_id"]:
            raise ValueError("Case order differs from the frozen design.")
        status_path = batch / f"case-{index}-status.json"
        status = flow.read_json(status_path) if status_path.exists() else {}
        remember(status_path)
        run = (flow.ROOT / status["artifacts_directory"]).resolve() if status.get("artifacts_directory") else None
        calls = load_jsonl(run / "api_calls.jsonl") if run else []
        actions = [call for call in calls if call.get("task") == "mcts_action"]
        empty = [call for call in actions if not (call.get("response") or "").strip()]
        retrieval = load_jsonl(run / "retrieval_calls.jsonl") if run else []
        embedding_path = run / "embedding_api_calls.json" if run else None
        embedding = flow.read_json(embedding_path) if embedding_path and embedding_path.exists() else []
        console_path = run / "console.log" if run else None
        console = console_path.read_text(encoding="utf-8", errors="replace") if console_path and console_path.exists() else ""
        if run:
            for name in ["manifest.json", "input.json", "diagnosis.json", "diagnosis.md", "api_calls.jsonl",
                         "retrieval_calls.jsonl", "embedding_api_calls.json", "console.log"]:
                remember(run / name)
        probe = status.get("api_probe") or {}
        rows.append({
            "case_id": case["case_id"], "run_id": prediction.get("run_id"), "status": prediction["status"],
            "reference_labels": case["reference_labels"], "raw_label_response": prediction.get("labels", "<missing or ambiguous>"),
            "label_response_lines": [n + 1 for n, c in enumerate(calls) if c.get("task") == "label"],
            "parsed_labels": scored["parsed_labels"], "exact_match": scored["exact_match"], "f1": scored["f1"],
            "label_format_valid": scored["label_format_valid"], "root_cause_text": plain_text(prediction["root_cause"]),
            "diagnosis_responses": len(calls), "diagnosis_tokens": prediction["total_tokens"],
            "elapsed_seconds": prediction.get("elapsed_seconds"), "mcts_actions": len(actions),
            "prefix_failures": sum(not prefix_matches(c.get("response") or "") for c in actions),
            "empty_actions": len(empty), "empty_action_tokens": sum((c.get("usage") or {}).get("total_tokens", 0) for c in empty),
            "console_parse_retries": console.count("Fail to parse the response, retrying ..."),
            "finish_reasons": dict(Counter(c.get("finish_reason") for c in calls)),
            "retrieval_log_present": bool(run and (run / "retrieval_calls.jsonl").exists()),
            "retrieval_hit_counts": [len(item["results"]) for item in retrieval],
            "retrieval_thresholds": sorted({item["threshold"] for item in retrieval}),
            "embedding_log_present": bool(embedding_path and embedding_path.exists()), "embedding_requests": len(embedding),
            "embedding_tokens": sum((item.get("usage") or {}).get("total_tokens", 0) for item in embedding),
            "probe_record_present": bool(probe), "probe_tokens": (probe.get("usage") or {}).get("total_tokens", 0),
            "raw_directory": status.get("artifacts_directory"),
        })
    notes_path = batch / "analysis-notes.json"
    notes = flow.read_json(notes_path) if notes_path.exists() else {}
    if not isinstance(notes, dict) or not isinstance(notes.get("cases", {}), dict):
        raise ValueError("Editorial notes must be an object with a cases object.")
    remember(notes_path)
    drift = [name for name, expected in state["source_sha256"].items()
             if not (flow.ROOT / name).is_file() or flow.digest(flow.ROOT / name) != expected]
    return {"generator_version": VERSION, "language": "en", "batch_name": state["batch_name"],
            "protocol_id": protocol["protocol_id"], "scored_at": state["scored_at"],
            "configuration": protocol["fixed_runtime"], "summaries": score["summaries"], "cases": rows,
            "editorial_notes": notes, "workspace_changes_since_frozen_run": sorted(drift),
            "verification": "Protocol, input bytes, raw predictions, usage, and frozen scores verified offline.",
            "independent_human_evidence_review": "Not performed by this generator.",
            "source_artifact_sha256": evidence, "generator_sha256": flow.digest(Path(__file__)),
            "scorer_sha256": scorer_hash, "new_model_calls": 0, "new_embedding_calls": 0}


def render(data):
    rows, config = data["cases"], data["configuration"]
    summary = data["summaries"]["full_dbot"]
    total = lambda key: sum(row[key] or 0 for row in rows)
    lines = [f"Five-case baseline {data['batch_name']}: results and analysis", "=" * 65,
             f"Protocol: {data['protocol_id']}", f"Scored at: {data['scored_at']}",
             f"Report generator: {data['generator_version']} (English, offline)", "",
             "1. Purpose and scope", "",
             "This baseline replays all five bundled cases once using saved historical evidence.",
             "It does not inject database anomalies or execute repairs. These are development",
             "cases, not an independent test set or a claim of reproducing paper accuracy.",
             "This report reuses the existing collector and evaluate_offline scorer. Tables",
             "are generated from saved artifacts. No model or embedding requests are made.",
             "Editorial review notes, when supplied, are identified separately below.", "",
             "2. Frozen configuration", "",
             f"Diagnosis model: {config['model']}; reasoning effort: {config['reasoning_effort']}.",
             f"Embedding: {config['embedding']}; retrieval distance threshold: {config['tool_distance_threshold']}.",
             f"PostgreSQL: {config['postgresql']}; agent temperatures: {json.dumps(config['agent_temperatures'])}.", "",
             "3. Label results", ""]
    for row in rows:
        lines += [f"{row['case_id']}: {row['status']}", "  Reference: " + json.dumps(row["reference_labels"]),
                  "  Raw label response: " + str(row["raw_label_response"]),
                  f"  Exact match: {row['exact_match']}; F1: {row['f1']:.6f}; valid label format: {row['label_format_valid']}."]
    lines += ["", "4. Aggregate scoring", "",
              f"Planned runs: {summary['planned_runs']}; statuses: {json.dumps(summary['statuses'])}.",
              f"Completion: {summary['completion_rate']:.1%}; scoreable: {summary['scoreable_rate']:.1%}.",
              f"Exact-set accuracy: {summary['exact_set_accuracy']:.1%}; macro case F1: {summary['macro_case_f1']:.6f}.",
              f"Micro precision: {summary['micro_precision']:.6f}; recall: {summary['micro_recall']:.6f}; F1: {summary['micro_f1']:.6f}.",
              f"TP={summary['tp']}; FP={summary['fp']}; FN={summary['fn']}.",
              "A literal None is a valid empty prediction under this protocol, not a collector",
              "format error. It receives no credit for reference labels. Label agreement and",
              "evidence-supported causal diagnosis are separate outcomes. No fuzzy remapping,",
              "answer-dependent aliases, or independent model judge is used.", "",
              "5. Retrieval and intermediate actions", "",
              "Case | retrieval hits per call | MCTS actions | prefix failures | empty actions | parse retries"]
    for row in rows:
        hits = str(row["retrieval_hit_counts"]) if row["retrieval_log_present"] else "log unavailable"
        lines.append(f"{row['case_id']} | {hits} | {row['mcts_actions']} | {row['prefix_failures']} | {row['empty_actions']} | {row['console_parse_retries']}")
    hits = [n for row in rows for n in row["retrieval_hit_counts"]]
    lines += [f"Logged retrievals: {len(hits)}; nonempty: {sum(n > 0 for n in hits)}; records including repeats: {sum(hits)}.",
              "A retrieval hit provides general knowledge, not confirmation of a cause.",
              "Prefix diagnostics check the baseline Thought/Action/Action Input pattern;",
              "they do not execute the full parser or measure complete tool-call success.",
              "The baseline UCT loop requests another action after a None parse result.",
              f"Empty/whitespace action responses: {total('empty_actions')}; their logged tokens: {total('empty_action_tokens'):,}.",
              "Inspect raw responses and retry logs before attributing cost or low quality to",
              "one component. This report does not establish why a model returned empty content",
              "or ignored the required format.", "", "6. Recorded usage and time", "",
              "Case | diagnosis responses | diagnosis tokens | elapsed seconds"]
    for row in rows:
        elapsed = f"{row['elapsed_seconds']:.3f}" if row["elapsed_seconds"] is not None else "unavailable"
        lines.append(f"{row['case_id']} | {row['diagnosis_responses']} | {row['diagnosis_tokens']:,} | {elapsed}")
    lines += [f"Total diagnosis responses: {total('diagnosis_responses')}; diagnosis tokens: {total('diagnosis_tokens'):,}.",
              f"Recorded elapsed time summed across cases: {total('elapsed_seconds'):.3f} seconds.",
              f"Logged embedding requests: {total('embedding_requests')}; embedding tokens: {total('embedding_tokens')}.",
              f"Saved probe records: {total('probe_record_present')}; probe tokens: {total('probe_tokens')}.",
              "Counts describe available logs, not an invoice or every possible failed request.",
              "Diagnosis, embedding, and probe tokens are separate; no prices are assumed.", "",
              "7. Recorded root-cause text and editorial review notes", ""]
    notes = data["editorial_notes"]
    for note in notes.get("general", []):
        lines += ["Review note: " + note, ""]
    if not notes:
        lines += ["No editorial notes supplied. Review evidence support separately.", ""]
    for row in rows:
        lines += [row["case_id"], "-" * 40, "Recorded model analysis (not independently validated):",
                  row["root_cause_text"] or "No saved root-cause text.", ""]
        for note in notes.get("cases", {}).get(row["case_id"], []):
            lines += ["Review note: " + note, ""]
    lines += ["8. Reproducibility and limits", "", data["verification"],
              "The saved batch, inputs, responses, predictions, and scores were not rewritten.",
              "Run-source fingerprints remain historical records; reporting tools may change.",
              f"Current files differing from the frozen snapshot: {len(data['workspace_changes_since_frozen_run'])}."]
    lines += ["  " + name for name in data["workspace_changes_since_frozen_run"]]
    lines += ["No independent human evidence rating is produced by this generator.",
              "Missing measurements, time-field issues, and detector limitations remain relevant.",
              "A completed report is not proof that every intermediate action was valid.", "",
              "9. Evidence entry points", "",
              "protocol.json, batch.json, case-*-status.json, predictions.json, score.json.",
              "analysis-summary.json contains the statistics and source artifact hashes."]
    for row in rows:
        lines.append(f"{row['case_id']}: {row['raw_directory'] or 'no saved run directory'}; label response lines: {row['label_response_lines']}.")
    return "\n".join(lines) + "\n"


def generate_analysis(value, overwrite=False):
    import workflow as flow

    batch = flow.batch_path(value)
    data = assemble(batch)
    outputs = {batch / "analysis.txt": render(data),
               batch / "analysis-summary.json": json.dumps(data, indent=2) + "\n"}
    for path, content in outputs.items():
        if path.exists() and path.read_text(encoding="utf-8") != content and not overwrite:
            raise FileExistsError("Analysis changed; use --replace-analysis to replace derived reports only.")
    for path, content in outputs.items():
        if not path.exists() or path.read_text(encoding="utf-8") != content:
            path.write_text(content, encoding="utf-8")
    print("ANALYSIS:", (batch / "analysis.txt").relative_to(flow.ROOT).as_posix(), flush=True)
    return batch / "analysis.txt"
