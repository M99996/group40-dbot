"""Check English report generation without Docker, models, or score rewrites."""

import contextlib
import io
import json
import runpy
import sys
import unittest
from pathlib import Path
from unittest.mock import patch

import analysis_report as report
import workflow as flow
import test_workflow as fixtures


class AnalysisReportTests(unittest.TestCase):
    setUp = fixtures.WorkflowTests.setUp
    tearDown = fixtures.WorkflowTests.tearDown
    prepare = fixtures.WorkflowTests.prepare
    run_batch = fixtures.WorkflowTests.run_batch

    def scored_batch(self):
        batch = self.run_batch()
        flow.collect_and_score(batch)
        return batch

    def test_scoring_automatically_generates_english_analysis(self):
        batch = self.scored_batch()
        text = (batch / "analysis.txt").read_text(encoding="utf-8")
        self.assertIn("results and analysis", text)
        self.assertIn("Exact-set accuracy: 100.0%", text)
        self.assertIn("No editorial notes supplied", text)
        self.assertFalse(any("\u3400" <= c <= "\u9fff" for c in text))
        self.assertEqual(flow.read_json(batch / "analysis-summary.json")["new_model_calls"], 0)

    def test_regeneration_is_idempotent_and_preserves_frozen_artifacts(self):
        batch = self.scored_batch()
        names = ["batch.json", "score.json", "predictions.json", "protocol.json", "analysis.txt"]
        before = {name: flow.digest(batch / name) for name in names}
        report.generate_analysis(batch)
        self.assertEqual(before, {name: flow.digest(batch / name) for name in names})

    def test_updated_reporting_source_is_disclosed_without_rewriting_history(self):
        batch = self.scored_batch()
        state = flow.read_json(batch / "batch.json")
        state["source_sha256"] = {"experiments/five_case_baseline/workflow.py": "historical-hash"}
        flow.save_state(batch, state)
        before = flow.digest(batch / "batch.json")
        with self.assertRaisesRegex(ValueError, "Source changed"):
            flow.validate_batch(batch)
        data = report.assemble(batch)
        self.assertEqual(data["workspace_changes_since_frozen_run"], ["experiments/five_case_baseline/workflow.py"])
        self.assertEqual(before, flow.digest(batch / "batch.json"))

    def test_tampered_score_is_rejected(self):
        batch = self.scored_batch()
        score = flow.read_json(batch / "score.json")
        score["summaries"]["full_dbot"]["exact_set_accuracy"] = 0
        (batch / "score.json").write_text(json.dumps(score), encoding="utf-8")
        with self.assertRaisesRegex(ValueError, "scores do not reproduce"):
            report.assemble(batch)

    def test_tampered_actual_input_is_rejected(self):
        batch = self.scored_batch()
        status = flow.read_json(batch / "case-1-status.json")
        path = flow.ROOT / status["artifacts_directory"] / "input.json"
        path.write_text("{}", encoding="utf-8")
        with self.assertRaisesRegex(ValueError, "Actual input bytes"):
            report.assemble(batch)

    def test_changed_notes_need_explicit_report_replacement(self):
        batch = self.scored_batch()
        flow.write_new(batch / "analysis-notes.json", {"general": ["Editorial fixture only."]})
        before = flow.digest(batch / "score.json")
        with self.assertRaises(FileExistsError):
            report.generate_analysis(batch)
        report.generate_analysis(batch, overwrite=True)
        self.assertIn("Editorial fixture only.", (batch / "analysis.txt").read_text())
        self.assertEqual(before, flow.digest(batch / "score.json"))

    def test_analysis_only_cli_does_not_call_run_or_scoring(self):
        batch = self.scored_batch()
        script = Path(flow.__file__).with_name("03_collect_and_score.py")
        with patch.object(sys, "argv", [str(script), "--batch", str(batch), "--analysis-only"]), \
                patch.object(flow, "collect_and_score", side_effect=AssertionError("Unexpected scoring")), \
                patch.object(flow, "run_cases", side_effect=AssertionError("Unexpected diagnosis")):
            with contextlib.redirect_stdout(io.StringIO()):
                runpy.run_path(str(script), run_name="__main__")

    def test_plain_text_keeps_sql_comparison_operators(self):
        self.assertIn("id < 10", report.plain_text("SQL<br>WHERE id < 10;<br>Done"))
        self.assertTrue(report.prefix_matches("Thought: check\nAction: inspect\nAction Input: {}"))
        self.assertFalse(report.prefix_matches("A diagnosis without the action protocol."))
