"""Check that diagnosis inputs preserve evidence without exposing ground truth."""

import copy
import json
import os
import runpy
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from environment_checks.preflight import SOURCE
from prepare_runtime import DIAGNOSTIC_INPUT_MODE, sanitize_case, prepare_case
from run_case import save_completed_diagnosis


class RecordedCaseTests(unittest.TestCase):
    def setUp(self):
        self.source = json.loads((SOURCE / "test_cases/testing_cases_2.json").read_text(encoding="utf-8"))

    def test_evidence_is_preserved_without_mutating_source(self):
        before = copy.deepcopy(self.source)
        result = sanitize_case(self.source)
        self.assertEqual(self.source, before)
        for field in ["exceptions", "alerts", "workload", "slow_queries", "start_time", "end_time"]:
            self.assertEqual(result[field], before[field])

    def test_ground_truth_and_injection_commands_are_removed(self):
        result = sanitize_case(self.source)
        for field in ["labels", "command", "script", "description", "desc"]:
            self.assertNotIn(field, result)

    def test_catalog_entries_are_rejected_as_incomplete_input(self):
        catalog = json.loads((SOURCE / "diagnostic_files/public_testing_set/all_anomalies.jsonl")
                             .read_text(encoding="utf-8"))
        with self.assertRaisesRegex(ValueError, "recorded exceptions"):
            sanitize_case(catalog["0"])

    def test_default_case_preparation_records_the_evidence_only_copy(self):
        source = SOURCE / "test_cases/testing_cases_2.json"
        original = source.read_bytes()
        with tempfile.TemporaryDirectory() as directory:
            path, metadata = prepare_case(source, directory)
            self.assertNotEqual(metadata["source_sha256"], metadata["input_sha256"])
            self.assertEqual(metadata["input_mode"], DIAGNOSTIC_INPUT_MODE)
            self.assertEqual(metadata["removed_fields"], ["command", "description", "labels", "script"])
            self.assertEqual(json.loads(path.read_bytes()), sanitize_case(self.source))
            self.assertEqual(source.read_bytes(), original)


class DiagnosisArtifactTests(unittest.TestCase):
    def test_native_markdown_report_is_saved_with_recorded_usage(self):
        report = "# Diagnosis\n\n| Root Cause | Repeated DELETE statements. |\n"
        with tempfile.TemporaryDirectory() as directory:
            output = Path(directory)
            native = output / "native.jsonl"
            native.write_text(json.dumps({"report": report}), encoding="utf-8")
            (output / "api_calls.jsonl").write_text('{"usage": {"total_tokens": 11}}\n', encoding="utf-8")
            manifest = {}
            save_completed_diagnosis(native, output, manifest)
            self.assertEqual((output / "diagnosis.md").read_text(encoding="utf-8"), report)
            self.assertEqual(json.loads((output / "diagnosis.json").read_text(encoding="utf-8"))["report"], report)
            self.assertTrue(manifest["live_diagnosis_complete"])
            self.assertEqual(manifest["total_tokens"], 11)

    def test_markdown_without_root_cause_is_not_counted_as_complete(self):
        with tempfile.TemporaryDirectory() as directory:
            output = Path(directory)
            native = output / "native.jsonl"
            native.write_text(json.dumps({"report": "| Root Cause |   |\n"}), encoding="utf-8")
            manifest = {}
            with self.assertRaisesRegex(RuntimeError, "no root cause analysis"):
                save_completed_diagnosis(native, output, manifest)
            self.assertFalse((output / "diagnosis.json").exists())
            self.assertNotIn("live_diagnosis_complete", manifest)


class LunaRequestTests(unittest.TestCase):
    def test_pinned_sdk_serializes_the_luna_request_contract(self):
        import httpx
        from openai import OpenAI

        prepare = runpy.run_path(str(SOURCE / "multiagents/llms/request_params.py"))["chat_request_parameters"]
        captured = []

        def transport(request):
            captured.append(json.loads(request.content))
            return httpx.Response(200, json={
                "id": "request-contract-test", "object": "chat.completion", "created": 0,
                "model": "gpt-6-luna", "choices": [{"index": 0, "finish_reason": "stop",
                    "message": {"role": "assistant", "content": "contract-test"}}],
                "usage": {"prompt_tokens": 0, "completion_tokens": 0, "total_tokens": 0},
            })

        # Mock transport verifies serialization only and never reaches an API.
        with patch.dict(os.environ, {"DBOT_REASONING_EFFORT": "none"}):
            options = prepare({"model": "gpt-6-luna", "max_tokens": 128,
                               "temperature": 0, "top_p": 1, "stop": None,
                               "presence_penalty": 0, "frequency_penalty": 0, "n": 1})
            with OpenAI(api_key="request-contract-test", http_client=httpx.Client(
                    transport=httpx.MockTransport(transport))) as client:
                client.chat.completions.create(messages=[{"role": "user", "content": "check"}], **options)
        self.assertEqual(len(captured), 1)
        self.assertEqual(captured[0]["model"], "gpt-6-luna")
        self.assertEqual(captured[0]["reasoning_effort"], "none")
        self.assertEqual(captured[0]["max_completion_tokens"], 128)
        self.assertEqual(captured[0]["temperature"], 0)
        for name in ["max_tokens", "stop", "presence_penalty", "frequency_penalty", "n"]:
            self.assertNotIn(name, captured[0])


class EmbeddingAuditTests(unittest.TestCase):
    def test_fingerprint_survives_native_json_encoding_patch(self):
        from knowledge_index.ada_runtime import digest
        original = json.dumps
        value = {"description": "中文 metadata", "metrics": ["cpu_usage"]}
        expected = digest(value)

        def native_encoding_patch(item, **kwargs):
            kwargs["ensure_ascii"] = False
            return original(item, **kwargs)

        with patch.object(json, "dumps", native_encoding_patch):
            self.assertEqual(digest(value), expected)


if __name__ == "__main__":
    unittest.main()
