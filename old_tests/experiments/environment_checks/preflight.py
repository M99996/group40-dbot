"""Inspect the reproduction environment without exposing credentials."""

import argparse
import hashlib
import importlib.metadata
import json
import os
import platform
import runpy
import sys
from datetime import datetime, timezone
from pathlib import Path
if not __package__:
    sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from result_paths import ENVIRONMENT_RESULTS, ROOT

SOURCE = ROOT / "third_party" / "DB-GPT"

try:
    from dotenv import load_dotenv
    profile = {}
    if os.environ.get("DBOT_USE_RUN_PROFILE") == "1":
        profile = {name: os.environ[name] for name in ("DBOT_MODEL", "DBOT_REASONING_EFFORT", "DBOT_EMBEDDING_MODEL")
                   if name in os.environ}
    load_dotenv(ROOT / ".env", override=True)
    os.environ.update(profile)
except ImportError:
    pass


def write_json(path, data):
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(data, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")


def probe_api():
    if not os.environ.get("OPENAI_API_KEY"):
        return {"ok": False, "error": "missing_api_key"}
    from openai import OpenAI, APIStatusError

    client = OpenAI(timeout=30, max_retries=0)
    model = os.environ.get("DBOT_MODEL", "gpt-6-luna")
    options = runpy.run_path(str(SOURCE / "multiagents/llms/request_params.py"))
    parameters = options["chat_request_parameters"]({"model": model, "max_tokens": 16, "temperature": 0})
    try:
        response = client.chat.completions.create(
            messages=[{"role": "user", "content": "Reply OK."}], **parameters,
        )
        return {"ok": True, "model": response.model,
                "usage": response.usage.model_dump() if response.usage else None}
    except APIStatusError as error:
        body = error.body if isinstance(error.body, dict) else {}
        details = body.get("error", body)
        details = details if isinstance(details, dict) else {}
        return {"ok": False, "http_status": error.status_code,
                "error": details.get("code") or type(error).__name__,
                "error_type": details.get("type"), "model": model}
    except Exception as error:
        return {"ok": False, "error": type(error).__name__, "model": model}
    finally:
        client.close()


def inspect_environment(check_api=False):
    packages = {}
    for name in ["torch", "numpy", "pydantic", "langchain", "openai", "httpx",
                 "sentence-transformers", "transformers", "chromadb", "fschat", "SQLAlchemy"]:
        try:
            packages[name] = importlib.metadata.version(name)
        except importlib.metadata.PackageNotFoundError:
            packages[name] = None
    cases = []
    for path in sorted((SOURCE / "test_cases").glob("*.json")):
        data = json.loads(path.read_text(encoding="utf-8"))
        cases.append({"case_id": path.stem,
                      "sha256": hashlib.sha256(path.read_bytes()).hexdigest(),
                      "has_metrics": bool(data.get("exceptions")),
                      "has_alerts": bool(data.get("alerts"))})
    public = json.loads((SOURCE / "diagnostic_files/public_testing_set/all_anomalies.jsonl")
                        .read_text(encoding="utf-8"))
    report = {"checked_at": datetime.now(timezone.utc).isoformat(),
              "python": platform.python_version(), "platform": platform.platform(),
              "api_key_present": bool(os.environ.get("OPENAI_API_KEY")),
              "configured_model": os.environ.get("DBOT_MODEL", "gpt-6-luna"),
              "reasoning_effort": os.environ.get("DBOT_REASONING_EFFORT", "none"),
              "packages": packages, "complete_examples": cases,
              "public_anomaly_count": len(public),
              "public_anomalies_with_metrics": sum(bool(x.get("exceptions")) for x in public.values())}
    if check_api:
        report["api_probe"] = probe_api()
    return report


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--check-api", action="store_true")
    parser.add_argument("--output", type=Path, default=ENVIRONMENT_RESULTS / "preflight.json")
    args = parser.parse_args()
    report = inspect_environment(args.check_api)
    write_json(args.output, report)
    print(json.dumps(report, indent=2))
    if args.check_api and not report["api_probe"]["ok"]:
        return 2
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
