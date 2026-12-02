"""Shared paths and reporter request checks for the label prompt comparison."""

from copy import deepcopy
import hashlib
import json
from pathlib import Path
import re
import sys
import time
from types import SimpleNamespace
from unittest.mock import Mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from five_case_baseline import workflow as flow
from offline_audit.audit_cases_offline import SOURCE, native_function


ROOT = flow.ROOT
RESULTS = ROOT / "results/label_extraction_retest"
ARCHIVE = ROOT / "results/cpu_evidence_ablation/luna-ab-01/comparison.json"
REPORTER = "multiagents/agents/reporter.py"
REPORT_MARKER = "[REFINED ROOT-CAUSE REPORT]"


def batch_directory(name):
    if not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9_.-]*", name):
        raise ValueError("Use a single batch name with letters, digits, dots, underscores, or hyphens.")
    return RESULTS / name


def read_jsonl(path):
    return [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines() if line.strip()]


def only_call(calls, task):
    (result,) = ((line, row) for line, row in enumerate(calls, 1) if row["task"] == task)
    return result


def json_digest(value):
    encoded = json.dumps(value, ensure_ascii=False, sort_keys=True).encode("utf-8")
    return hashlib.sha256(encoded).hexdigest()


def reporter_prompt(report, language="en"):
    method = native_function(REPORTER, "add_diagnosis_labels", {"time": time}, owner="ReporterAgent")
    llm = Mock()
    llm.parse.return_value = {"content": "None"}
    reporter = SimpleNamespace(report={"root cause": report}, language=language, name="ChiefDBA",
                               role_description="", messages=[], llm=llm)
    method(reporter)
    llm.parse.assert_called_once_with(role="ChiefDBA", task="label")
    return llm.change_messages.call_args.args[1][-1]["content"]


def label_input(calls):
    refine_line, refined = only_call(calls, "refine_root_cause")
    label_line, label = only_call(calls, "label")
    if label_line <= refine_line or label["messages"][-1]["role"] != "user":
        raise ValueError("Expected the reporter label request after report refinement.")
    remove_charts = native_function("multiagents/llms/openai.py", "remove_charts", {"re": re})
    return remove_charts(refined["response"]), label, refine_line, label_line


def with_prompt(messages, prompt):
    copy = deepcopy(messages)
    copy[-1]["content"] = prompt
    return copy


def read_protocol(batch):
    protocol = flow.read_json(batch / "protocol.json")
    if flow.digest(SOURCE / REPORTER) != protocol["reporter_sha256"]:
        raise ValueError("Reporter source changed after preparation. Use a new batch.")
    return protocol


def atomic_json(path, data):
    temporary = path.with_suffix(".json.tmp")
    temporary.write_text(json.dumps(data, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    temporary.replace(path)
