"""Record API calls and use only the token counts returned by the provider."""

import json
import time
from uuid import uuid4

STAGES = ("diagnosis", "embedding", "summary", "process_review")
TOKENS = ("input_tokens", "output_tokens", "total_tokens")


def record_call(journal, stage, model, request):
    call_id = uuid4().hex

    def write(event, **fields):
        with journal.open("a", encoding="utf-8") as stream:
            stream.write(json.dumps({"id": call_id, "event": event, **fields}) + "\n")

    write("start", stage=stage, requested_model=model)
    started = time.monotonic()
    try:
        response = request()
    except Exception as error:
        write("finish", status=type(error).__name__,
              seconds=round(time.monotonic() - started, 3))
        raise
    usage = getattr(response, "usage", None)
    tokens = {}
    if usage is not None:
        tokens = {
            "input_tokens": getattr(usage, "prompt_tokens", None),
            "output_tokens": 0 if stage == "embedding" else getattr(usage, "completion_tokens", None),
            "total_tokens": getattr(usage, "total_tokens", None),
        }
    write("finish", status="returned", tokens=tokens, response_model=getattr(response, "model", None),
          seconds=round(time.monotonic() - started, 3))
    return response


def summarize_usage(journal):
    summary = {
        stage: {"calls": 0, "unknown": dict.fromkeys(TOKENS, 0), **dict.fromkeys(TOKENS, 0)}
        for stage in STAGES
    }
    if not journal.exists():
        return summary
    started, finished = {}, {}
    for line in journal.read_text(encoding="utf-8").splitlines():
        try:
            row = json.loads(line)
        except json.JSONDecodeError:
            # A killed native process can leave a partial final journal line.
            continue
        if row["event"] == "start":
            started[row["id"]] = row
        else:
            finished[row["id"]] = row
    for identifier, request in started.items():
        stage = summary[request["stage"]]
        stage["calls"] += 1
        tokens = finished.get(identifier, {}).get("tokens", {})
        for name in TOKENS:
            count = tokens.get(name)
            if type(count) is int and count >= 0:
                stage[name] += count
            else:
                stage["unknown"][name] += 1
    return summary
