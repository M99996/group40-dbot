"""Verify workflow sequencing, paid-run guards, and scoring using local fakes."""

import json
from pathlib import Path
import runpy
import shutil
import sys
import tempfile
import unittest
from unittest.mock import patch

import workflow as flow
from prepare_runtime import prepare_case


class FakeDocker:
    def __init__(self, run_root):
        self.run_root = run_root
        self.commands = []
        self.paid_cases = []
        self.failure_case = None
        self.blocked_case = None
        self.interrupt_once = None
        self.model = "gpt-6-luna"

    def host_path(self, value):
        return flow.ROOT / value.removeprefix("/workspace/")

    def __call__(self, command, log=None):
        self.commands.append(command)
        if log:
            flow.write_new(log, {"fixture": "No Docker process was started."})
        if "-c" in command:
            flow.write_new(self.host_path(command[-1]), {
                "configured_model": self.model, "reasoning_effort": "none",
                "embedding_model": "text-embedding-ada-002", "api_key_present": True})
        if "experiments/run_case.py" not in command:
            return 0
        source = self.host_path(command[command.index("--case") + 1])
        case_id = source.stem
        self.paid_cases.append(case_id)
        if case_id == self.interrupt_once:
            self.interrupt_once = None
            raise RuntimeError("Synthetic interruption before status save.")
        status_path = self.host_path(command[command.index("--status-file") + 1])
        run = self.run_root / case_id
        run.mkdir()
        _, case_metadata = prepare_case(source, run)
        status = "completed"
        if case_id == self.failure_case:
            status = "failed"
        if case_id == self.blocked_case:
            status = "blocked_api_access"
        reference = flow.read_json(source)["labels"]
        calls = [{"task": "label", "response": json.dumps(reference),
                  "usage": {"total_tokens": 7}}] if status == "completed" else [
                      {"task": "analysis", "response": "Synthetic partial output.",
                       "usage": {"total_tokens": 3}}]
        (run / "api_calls.jsonl").write_text("\n".join(json.dumps(call) for call in calls) + "\n",
                                            encoding="utf-8")
        if status == "completed":
            flow.write_new(run / "diagnosis.json", {
                "report": "| Root Cause | Synthetic scorer fixture only. |\n"})
        flow.write_new(status_path, {
            "case_id": case_id, "status": status, "run_id": run.name,
            "input_sha256": case_metadata["input_sha256"], "source_sha256": case_metadata["source_sha256"],
            "input_mode": case_metadata["input_mode"], "model": self.model,
            "reasoning_effort": "none", "embedding_model": "text-embedding-ada-002",
            "artifacts_directory": run.relative_to(flow.ROOT).as_posix(), "elapsed_seconds": 1})
        return 0 if status == "completed" else 2 if status == "blocked_api_access" else 1


class WorkflowTests(unittest.TestCase):
    def setUp(self):
        self.private = (flow.ROOT / "results/private").resolve()
        self.private.mkdir(parents=True, exist_ok=True)
        self.scratch = Path(tempfile.mkdtemp(prefix="workflow-test-", dir=self.private)).resolve()
        self.assertTrue(self.scratch.is_relative_to(self.private))
        self.results = self.scratch / "batches"
        self.fake = FakeDocker(self.scratch)
        self.patches = [patch.object(flow, "RESULTS", self.results),
                        patch.object(flow, "existing_index", return_value={"fixture": True}),
                        patch.object(flow, "source_snapshot", return_value={})]
        for item in self.patches:
            item.start()

    def tearDown(self):
        for item in reversed(self.patches):
            item.stop()
        resolved = self.scratch.resolve()
        if not resolved.is_relative_to(self.private) or resolved == self.private:
            raise RuntimeError("Refusing cleanup outside the test scratch directory.")
        shutil.rmtree(resolved)

    def prepare(self):
        return flow.prepare("sample", command_runner=self.fake)

    def run_batch(self):
        batch = self.prepare()
        flow.run_cases(batch, command_runner=self.fake)
        return batch

    def test_preparation_never_starts_paid_cases(self):
        batch = self.prepare()
        state = flow.read_json(batch / "batch.json")
        self.assertTrue(state["prepared"])
        self.assertEqual(state["protocol_sha256"], flow.digest(flow.DEFAULT_PROTOCOL))
        self.assertEqual(self.fake.paid_cases, [])
        self.assertTrue(any("unittest" in cmd for cmd in self.fake.commands))

    def test_existing_batch_is_not_overwritten(self):
        batch = self.prepare()
        before = flow.digest(batch / "batch.json")
        with self.assertRaises(FileExistsError):
            self.prepare()
        self.assertEqual(flow.digest(batch / "batch.json"), before)

    def test_failed_offline_checks_leave_batch_unprepared(self):
        def failed_tests(command, log=None):
            return 1 if "unittest" in command else self.fake(command, log=log)
        with self.assertRaisesRegex(RuntimeError, "Command failed"):
            flow.prepare("sample", command_runner=failed_tests)
        batch = self.results / "sample"
        self.assertFalse(flow.read_json(batch / "batch.json")["prepared"])
        with self.assertRaisesRegex(ValueError, "Preparation did not finish"):
            flow.run_cases(batch, command_runner=self.fake)
        self.assertEqual(self.fake.paid_cases, [])

    def test_path_escape_is_rejected(self):
        with self.assertRaises(ValueError):
            flow.batch_path("../outside")
        with self.assertRaises(ValueError):
            flow.prepare("../outside", command_runner=self.fake)

    def test_five_cases_run_in_order_and_resume_skips_every_attempt(self):
        batch = self.run_batch()
        expected = [f"testing_cases_{i}" for i in range(1, 6)]
        self.assertEqual(self.fake.paid_cases, expected)
        flow.run_cases(batch, command_runner=self.fake)
        self.assertEqual(self.fake.paid_cases, expected)

    def test_one_failure_does_not_remove_a_case_or_its_usage(self):
        self.fake.failure_case = "testing_cases_2"
        batch = self.run_batch()
        score = flow.read_json(flow.collect_and_score(batch))
        summary = score["summaries"]["full_dbot"]
        self.assertEqual(summary["planned_runs"], 5)
        self.assertEqual(summary["statuses"], {"completed": 4, "failed": 1})
        predictions = flow.read_json(batch / "predictions.json")
        failed = next(row for row in predictions if row["case_id"] == "testing_cases_2")
        self.assertEqual(failed["total_tokens"], 3)
        self.assertEqual(summary["exact_set_accuracy"], 0.8)

    def test_api_block_stops_and_unrun_cases_stay_in_denominator(self):
        self.fake.blocked_case = "testing_cases_1"
        batch = self.run_batch()
        self.assertEqual(self.fake.paid_cases, ["testing_cases_1"])
        result = flow.read_json(flow.collect_and_score(batch))["summaries"]["full_dbot"]
        self.assertEqual(result["planned_runs"], 5)
        self.assertEqual(result["statuses"], {"blocked_api_access": 1, "not_run": 4})

    def test_interrupted_case_is_not_silently_retried(self):
        self.fake.interrupt_once = "testing_cases_1"
        batch = self.prepare()
        with self.assertRaisesRegex(RuntimeError, "Synthetic interruption"):
            flow.run_cases(batch, command_runner=self.fake)
        flow.run_cases(batch, command_runner=self.fake)
        self.assertEqual(self.fake.paid_cases.count("testing_cases_1"), 1)
        self.assertEqual(len(self.fake.paid_cases), 5)
        summary = flow.read_json(flow.collect_and_score(batch))["summaries"]["full_dbot"]
        self.assertEqual(summary["statuses"], {"not_run": 1, "completed": 4})

    def test_changed_effective_model_blocks_paid_calls(self):
        batch = self.prepare()
        self.fake.model = "different-model"
        with self.assertRaisesRegex(ValueError, "Runtime differs"):
            flow.run_cases(batch, command_runner=self.fake)
        self.assertEqual(self.fake.paid_cases, [])
        self.assertFalse((self.results / ".diagnosis.lock").exists())

    def test_changed_source_and_protocol_are_rejected(self):
        batch = self.prepare()
        state = flow.read_json(batch / "batch.json")
        state["source_sha256"] = {"experiments/evaluate_offline.py": "changed"}
        flow.save_state(batch, state)
        with self.assertRaisesRegex(ValueError, "Source changed"):
            flow.run_cases(batch, command_runner=self.fake)
        state["source_sha256"] = {}
        flow.save_state(batch, state)
        (batch / "protocol.json").write_text("{}", encoding="utf-8")
        with self.assertRaisesRegex(ValueError, "protocol changed"):
            flow.run_cases(batch, command_runner=self.fake)
        self.assertEqual(self.fake.paid_cases, [])

    def test_ambiguous_labels_stay_a_format_failure(self):
        batch = self.run_batch()
        status = flow.read_json(batch / "case-1-status.json")
        path = flow.ROOT / status["artifacts_directory"] / "api_calls.jsonl"
        with path.open("a", encoding="utf-8") as stream:
            stream.write(json.dumps({"task": "label", "response": "[]"}) + "\n")
        score = flow.read_json(flow.collect_and_score(batch))
        row = next(row for row in score["runs"] if row["case_id"] == "testing_cases_1")
        self.assertFalse(row["label_format_valid"])
        self.assertEqual(row["f1"], 0)

    def test_foreign_artifact_directory_is_rejected(self):
        batch = self.run_batch()
        path = batch / "case-1-status.json"
        status = flow.read_json(path)
        status["artifacts_directory"] = "docs"
        path.write_text(json.dumps(status), encoding="utf-8")
        with self.assertRaisesRegex(ValueError, "results/private"):
            flow.collect_and_score(batch)

    def test_scoring_seals_the_batch_and_preserves_outputs(self):
        batch = self.run_batch()
        output = flow.collect_and_score(batch)
        before = flow.digest(output)
        with self.assertRaises(FileExistsError):
            flow.collect_and_score(batch)
        with self.assertRaisesRegex(ValueError, "has been scored"):
            flow.run_cases(batch, command_runner=self.fake)
        self.assertEqual(flow.digest(output), before)
        self.assertEqual(len(self.fake.paid_cases), 5)

    def test_premature_scoring_is_rejected(self):
        batch = self.prepare()
        with self.assertRaisesRegex(ValueError, "stage 02"):
            flow.collect_and_score(batch)

    def test_overlapping_diagnosis_is_blocked(self):
        batch = self.prepare()
        lock = self.results / ".diagnosis.lock"
        flow.write_new(lock, {"batch": batch.relative_to(flow.ROOT).as_posix()})
        with self.assertRaisesRegex(RuntimeError, "lock exists"):
            flow.run_cases(batch, command_runner=self.fake)
        self.assertEqual(self.fake.paid_cases, [])

    def test_root_cause_extraction_preserves_sql_pipes(self):
        self.assertEqual(flow.recorded_root_cause("| Root Cause | a || b |\n"), "a || b")
        self.assertEqual(flow.recorded_root_cause({"root cause": "Recorded analysis"}), "Recorded analysis")

    def test_combined_entry_prepare_only_stops_before_live_stage(self):
        batch = self.prepare()
        script = Path(flow.__file__).with_name("run_all.py")
        with patch.object(sys, "argv", [str(script), "--prepare-only"]), \
                patch.object(flow, "prepare", return_value=batch), \
                patch.object(flow, "run_cases") as run, \
                patch.object(flow, "collect_and_score") as collect:
            runpy.run_path(str(script), run_name="__main__")
        run.assert_not_called()
        collect.assert_not_called()
        self.assertEqual(self.fake.paid_cases, [])

    def test_combined_entry_runs_all_stages_with_fake_docker(self):
        batch = self.prepare()
        script = Path(flow.__file__).with_name("run_all.py")
        original_run = flow.run_cases
        with patch.object(sys, "argv", [str(script)]), \
                patch.object(flow, "prepare", return_value=batch), \
                patch.object(flow, "run_cases", side_effect=lambda value: original_run(value, command_runner=self.fake)):
            runpy.run_path(str(script), run_name="__main__")
        self.assertEqual(len(self.fake.paid_cases), 5)
        self.assertTrue((batch / "score.json").is_file())


if __name__ == "__main__":
    unittest.main()
