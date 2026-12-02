"""Replay the old and new reporter requests with the pinned Luna settings."""

import argparse
import json
import os
import time

from experiment import (
    REPORT_MARKER, ROOT, atomic_json, batch_directory, flow, json_digest, label_input,
    read_jsonl, read_protocol, reporter_prompt, with_prompt,
)
from evaluate_offline import normalize_label, parse_labels, score_prediction


def replay_inputs(protocol):
    for item in protocol["archived_inputs"]:
        path = ROOT / item["api_log"]
        if flow.digest(path) != item["api_log_sha256"]:
            raise ValueError("The saved trace changed after preparation: " + item["id"])
        report, request, _, _ = label_input(read_jsonl(path))
        old = request["messages"]
        new = with_prompt(old, reporter_prompt(report))
        if (json_digest(old) != item["old_messages_sha256"]
                or json_digest(new) != item["new_messages_sha256"]
                or request["request_parameters"] != item["request_parameters"]):
            raise ValueError("The replay request differs from the frozen pair: " + item["id"])
        yield item["id"], item, report, {"before": old, "after": new}, protocol["archive_repeat_count_per_prompt"]

    for identifier, control in protocol["synthetic_controls"].items():
        report = control["analysis"]
        old = [
            {"role": "system", "content": "You are a database troubleshooting expert preparing the final report."},
            {"role": "assistant", "content": control["prior_review"]},
            {"role": "user", "content": protocol["before_prompt_template"].replace(REPORT_MARKER, report)},
        ]
        parameters = protocol["archived_inputs"][0]["request_parameters"]
        item = {**control, "request_parameters": parameters}
        yield identifier, item, report, {"before": old, "after": with_prompt(old, reporter_prompt(report))}, (
            protocol["control_repeat_count_per_prompt"])


def score(text, item, report, version, protocol):
    vocabulary = protocol["label_vocabulary"]
    try:
        labels, duplicates = parse_labels(text)
        valid = isinstance(text, str) and not duplicates and set(labels) <= set(map(normalize_label, vocabulary))
        if version == "after" and text != "None":
            selected = json.loads(text)
            valid = valid and isinstance(selected, list) and bool(selected) and all(label in vocabulary for label in selected)
    except (ValueError, TypeError):
        valid, labels = False, []
    result = {"format_valid": valid, "normalized_labels": labels,
              "matches_report_assessment": valid and labels == sorted(map(normalize_label, item["expected_labels"]))}
    if "case_id" in item:
        case = next(case for case in protocol["cases"] if case["case_id"] == item["case_id"])
        result["reference_score"] = score_prediction(
            {"case_id": item["case_id"], "status": "completed", "root_cause": report, "labels": text},
            case["reference_labels"], vocabulary)
    return result


def run(name):
    from openai import OpenAI, OpenAIError

    batch = batch_directory(name)
    protocol = read_protocol(batch)
    model = protocol["fixed_runtime"]["model"]
    if os.environ.get("DBOT_MODEL", model) != model or not os.environ.get("OPENAI_API_KEY"):
        raise ValueError("The replay requires the frozen model and a locally configured API key.")
    inputs = list(replay_inputs(protocol))
    for _, item, _, _, _ in inputs:
        parameters = item["request_parameters"]
        if parameters["model"] != model or parameters["extra_body"]["reasoning_effort"] != protocol["fixed_runtime"]["reasoning_effort"]:
            raise ValueError("An archived request uses a different model or reasoning effort.")

    output = batch / "02_replays.json"
    lock = batch / ".label-replay.lock"
    with lock.open("x", encoding="utf-8"):
        pass
    try:
        protocol_hash = flow.digest(batch / "protocol.json")
        saved = flow.read_json(output) if output.exists() else {"protocol_sha256": protocol_hash, "responses": {}}
        if saved["protocol_sha256"] != protocol_hash:
            raise ValueError("The replay protocol changed after a response was saved.")
        with OpenAI(timeout=60, max_retries=2) as client:
            for index, (identifier, item, report, requests, repeats) in enumerate(inputs):
                for repeat in range(1, repeats + 1):
                    order = ("before", "after") if (index + repeat) % 2 else ("after", "before")
                    for version in order:
                        key = f"{identifier}/{repeat}/{version}"
                        if key in saved["responses"]:
                            continue
                        messages = requests[version]
                        started = time.monotonic()
                        try:
                            reply = client.chat.completions.create(messages=messages, **item["request_parameters"])
                        except OpenAIError as error:
                            status = getattr(error, "status_code", "unavailable")
                            raise RuntimeError(f"{key} failed with {type(error).__name__} (HTTP {status}).") from None
                        if reply.model != model:
                            raise ValueError("The API returned an unexpected model: " + reply.model)
                        response = reply.choices[0]
                        text = response.message.content
                        saved["responses"][key] = {
                            "model": reply.model, "messages_sha256": json_digest(messages),
                            "prior_messages_sha256": json_digest(messages[:-1]),
                            "response": text, "finish_reason": response.finish_reason,
                            "usage": reply.usage.model_dump() if reply.usage else None,
                            "elapsed_seconds": round(time.monotonic() - started, 3),
                            **score(text, item, report, version, protocol),
                        }
                        atomic_json(output, saved)
                        print(key, repr(text), flush=True)
    finally:
        lock.unlink()


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--batch-name", required=True)
    try:
        run(parser.parse_args().batch_name)
    except (OSError, RuntimeError, ValueError) as error:
        parser.exit(1, str(error) + "\n")
