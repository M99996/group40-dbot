"""Check diagnostic input and scoring boundaries without network."""

from contextlib import redirect_stdout
import copy
from datetime import datetime, timedelta
import io
import json
from pathlib import Path
import re
import runpy
import subprocess
import sys
import tempfile
import time
from types import SimpleNamespace
import unittest
from unittest.mock import Mock, patch

from dateutil import parser, tz
import numpy as np
import yaml

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from audit_cases_offline import ROOT, SOURCE, block_network, detector_audit, native_function, native_helpers
from evaluate_offline import (
    DEFAULT_PROTOCOL, evaluate_records, expected_input_sha256, normalize_label, parse_labels,
    score_prediction, verify_protocol_inputs,
)
from prepare_runtime import ALLOWED_INPUT_FIELDS, DIAGNOSTIC_INPUT_MODE, prepare_case
import run_case


class EvaluationTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.protocol = json.loads(DEFAULT_PROTOCOL.read_text(encoding="utf-8"))
        cls.vocabulary = cls.protocol["label_vocabulary"]

    def record(self, labels, **changes):
        record = {"case_id": "testing_cases_2", "status": "completed",
                  "labels": labels, "root_cause": "Observed workload; attribution remains uncertain."}
        record.update(changes)
        return record

    def score(self, labels, **changes):
        return score_prediction(self.record(labels, **changes), ["highly deletes"], self.vocabulary)

    def test_exact_match_and_syntactic_normalization(self):
        result = self.score("['  HIGHLY_DELETES  ']")
        self.assertTrue(result["exact_match"])
        self.assertEqual(result["f1"], 1)
        self.assertEqual(normalize_label(" CPU__CONTENTION "), "cpu contention")

    def test_extra_cpu_label_lowers_precision_and_exact_match(self):
        result = self.score(["highly deletes", "CPU CONTENTION"])
        self.assertFalse(result["exact_match"])
        self.assertEqual((result["tp"], result["fp"], result["fn"]), (1, 1, 0))
        self.assertEqual(result["precision"], 0.5)
        self.assertAlmostEqual(result["f1"], 2 / 3)

    def test_unknown_labels_are_not_silently_removed(self):
        result = self.score(["highly deletes", "unrecognized cause"])
        self.assertEqual(result["unknown_labels"], ["unrecognized cause"])
        self.assertEqual(result["fp"], 1)

    def test_duplicates_do_not_inflate_counts(self):
        result = self.score(["highly deletes", "HIGHLY_DELETES"])
        self.assertEqual(result["duplicate_labels"], 1)
        self.assertEqual(result["tp"], 1)

    def test_none_and_empty_list_miss_reference(self):
        for value in [None, "None", "null", [], "[]"]:
            with self.subTest(value=value):
                result = self.score(value)
                self.assertTrue(result["label_format_valid"])
                self.assertEqual((result["f1"], result["fn"]), (0, 1))

    def test_no_prose_extraction_or_automatic_format_repair(self):
        for value in ["Labels: ['highly deletes']", "```json\n[\"highly deletes\"]\n```",
                      "['highly deletes'", {"labels": ["highly deletes"]}, [1], [""]]:
            with self.subTest(value=value):
                result = self.score(value)
                self.assertFalse(result["label_format_valid"])
                self.assertEqual((result["tp"], result["f1"]), (0, 0))

    def test_failed_run_cannot_receive_credit_for_partial_labels(self):
        for status in ["failed", "timeout", "blocked", "not_run"]:
            result = self.score(["highly deletes"], status=status)
            self.assertFalse(result["scoreable"])
            self.assertEqual(result["fn"], 1)

    def test_missing_analysis_is_not_a_completed_diagnosis(self):
        result = self.score(["highly deletes"], root_cause="  ")
        self.assertFalse(result["scoreable"])
        self.assertEqual(result["f1"], 0)

    def test_compound_and_similar_labels_remain_distinct(self):
        labels, _ = parse_labels(["INSERT_LARGE_DATA", "highly concurrent commits or highly concurrent inserts"])
        self.assertEqual(len(labels), 2)

    def test_all_missing_runs_remain_in_denominator(self):
        report = evaluate_records([], self.protocol)["summaries"]["full_dbot"]
        self.assertEqual(report["planned_runs"], 5)
        self.assertEqual(report["supplied_runs"], 0)
        self.assertEqual(report["exact_set_accuracy"], 0)
        self.assertEqual(report["fn"], 7)

    def full_records(self):
        return [{"condition": "full_dbot", "replicate": 1, "case_id": case["case_id"],
                 "status": "completed", "labels": case["reference_labels"],
                 "root_cause": "Synthetic scorer fixture only.", "input_sha256": expected_input_sha256(case)}
                for case in self.protocol["cases"]]

    def test_complete_perfect_synthetic_grid(self):
        result = evaluate_records(self.full_records(), self.protocol)["summaries"]["full_dbot"]
        self.assertEqual(result["exact_set_accuracy"], 1)
        self.assertEqual(result["micro_f1"], 1)
        self.assertEqual(result["macro_case_f1"], 1)

    def test_one_missing_run_reduces_macro_denominator(self):
        records = self.full_records()[:-1]
        result = evaluate_records(records, self.protocol)["summaries"]["full_dbot"]
        self.assertEqual(result["exact_set_accuracy"], 0.8)
        self.assertEqual(result["macro_case_f1"], 0.8)

    def test_duplicate_and_unplanned_runs_are_rejected(self):
        records = self.full_records()
        with self.assertRaisesRegex(ValueError, "Duplicate"):
            evaluate_records(records + [records[0]], self.protocol)
        for updates in [{"replicate": 2}, {"replicate": True}, {"condition": "unplanned"}]:
            changed = dict(records[0], **updates)
            with self.assertRaises(ValueError):
                evaluate_records([changed], self.protocol)

    def test_wrong_or_unverified_input_hash_is_rejected(self):
        for value in [None, "wrong-case-hash", self.protocol["cases"][0]["source_sha256"]]:
            record = dict(self.full_records()[0], input_sha256=value)
            with self.assertRaisesRegex(ValueError, "frozen input"):
                evaluate_records([record], self.protocol)

    def test_evidence_support_is_never_inferred_from_label_agreement(self):
        result = self.score(["highly deletes"])
        self.assertEqual(result["evidence_support"], "not_automatically_scored")

    def test_frozen_case_hashes_and_annotations_match(self):
        verify_protocol_inputs(self.protocol)


class CaseInputBoundaryTests(unittest.TestCase):
    withheld = {field: f"__WITHHELD_{field.upper()}_FIXTURE__"
                for field in ("description", "desc", "command", "script", "extra_evaluation_metadata")}
    withheld["labels"] = ["__WITHHELD_REFERENCE_FIXTURE__"]

    def setUp(self):
        self.private = ROOT / "results/private"
        self.private.mkdir(parents=True, exist_ok=True)

    def test_five_frozen_inputs_are_invariant_to_withheld_fields(self):
        protocol = json.loads(DEFAULT_PROTOCOL.read_bytes())
        for case in protocol["cases"]:
            with self.subTest(case=case["case_id"]), tempfile.TemporaryDirectory(dir=self.private) as directory:
                root = Path(directory)
                original = SOURCE / "test_cases" / (case["case_id"] + ".json")
                original_bytes = original.read_bytes()
                data = json.loads(original_bytes)
                source = root / "test-with-metadata.json"
                source.write_text(json.dumps(data | self.withheld), encoding="utf-8")
                path, metadata = prepare_case(source, root)

                self.assertEqual(json.loads(path.read_bytes()), {key: data[key] for key in ALLOWED_INPUT_FIELDS
                                                                  if key in data})
                self.assertEqual(metadata["input_sha256"], case["input_sha256"])
                self.assertNotEqual(metadata["source_sha256"], case["source_sha256"])
                self.assertEqual(metadata["input_mode"], DIAGNOSTIC_INPUT_MODE)
                self.assertEqual(set(metadata["removed_fields"]), set(self.withheld))
                self.assertEqual(original.read_bytes(), original_bytes)

    def test_wrapper_and_native_evidence_paths_keep_markers_out_of_requests(self):
        with tempfile.TemporaryDirectory(dir=self.private) as directory, redirect_stdout(io.StringIO()):
            root = Path(directory)
            source = root / "__WITHHELD_CASE_NAME_FIXTURE__.json"
            data = json.loads((SOURCE / "test_cases/testing_cases_5.json").read_bytes())
            source.write_text(json.dumps(data | self.withheld), encoding="utf-8")
            native_inputs = []

            def record_native_command(command, **kwargs):
                self.assertEqual(Path(command[1]).name, "run_diagnose_audited.py")
                self.assertNotIn(str(source), command)
                path = Path(command[command.index("--anomaly_file") + 1])
                self.assertFalse((path.parent / "manifest.json").exists())
                native_inputs.append(path)
                return subprocess.CompletedProcess(command, 1)

            with patch.object(run_case, "ROOT", root), patch.object(run_case, "prepare_runtime", return_value=root), \
                    patch.object(run_case, "probe_api", return_value={"ok": True}), \
                    patch.object(run_case.subprocess, "run", side_effect=record_native_command), \
                    patch.object(sys, "argv", ["run_case.py", "--case", str(source),
                                               "--status-file", str(root / "status.json")]):
                self.assertEqual(run_case.main(), 1)
            self.assertEqual(len(native_inputs), 1)
            path = native_inputs[0]
            self.assertEqual(path.name, "input.json")
            self.assertEqual(json.loads(path.read_bytes()), {key: data[key] for key in ALLOWED_INPUT_FIELDS
                                                               if key in data})
            manifest = json.loads((path.parent / "manifest.json").read_bytes())
            self.assertEqual(manifest["ground_truth_labels"], self.withheld["labels"])
            self.assertNotIn("ground_truth_labels", json.loads((root / "status.json").read_bytes()))

            detector, lookup, flatten = native_helpers()
            anomaly = json.loads(path.read_bytes())
            anomaly["exceptions"] = flatten(anomaly)
            queries = []

            def search(query, **parameters):
                queries.append(query)
                return [SimpleNamespace(metadata={"desc": "General expert guidance."})]

            charts = root / "charts"
            charts.mkdir()
            config = yaml.safe_load((SOURCE / "prometheus_service_docker/prometheus_metrics.yaml")
                                    .read_text(encoding="utf-8"))
            scope = dict(args=SimpleNamespace(anomaly_file=path), json=json, np=np, copy=copy,
                         anomaly=anomaly, lookup_recorded_metric=lookup, detect_anomalies=detector, LANGUAGE="en",
                         prometheus_metrics={key: [row["query"] for row in value] if isinstance(value, list)
                                             else value["query"] for key, value in config.items()},
                         fetch_expert_kb_names=lambda: ["CpuExpert"], search_docs=search,
                         DIAGNOSTIC_RESULTS_PATH=str(root), current_diag_time=charts.name,
                         generate_prometheus_chart_content=lambda *args, **kwargs: "")
            for name in ("get_workload_sqls", "get_slow_queries", "obtain_values_of_metrics", "processed_values"):
                native_function("multiagents/tools/metrics.py", name, scope)
            for name in ("metric_analysis_results", "workload_analysis_results", "slow_query_analysis_results"):
                native_function("multiagents/tools/metric_monitor/anomaly_analysis.py", name, scope)
            api = "multiagents/tools/metric_monitor/api.py"
            monitor = native_function(api, "whether_is_abnormal_metric", scope)
            retrieve = native_function(api, "match_diagnose_knowledge", scope)
            cpu = monitor(0, 0, "cpu_usage")
            evidence, _, _ = retrieve(0, 0, "cpu")

            alert = native_function("multiagents/environments/dba.py", "extract_alert_info",
                                    dict(re=re, json=json, parser=parser, datetime=datetime,
                                         tz=tz, timedelta=timedelta, time=time))
            alert_text, alert_record = alert(anomaly["alerts"][0])
            prompts = runpy.run_path(str(SOURCE / "multiagents/prompt_templates/report_prompts.py"))
            llm = Mock()
            llm._construct_messages.side_effect = lambda text: [{"role": "user", "content": text}]
            llm.parse.side_effect = [{"content": "Load warning."}, {"content": "Recorded alert."}, {"content": "None"}]
            reporter = SimpleNamespace(language="en", start_time=anomaly["start_time"], alert_str=alert_text,
                                       alert_dict=[alert_record], name="ChiefDBA", role_description="Use observations.",
                                       anomaly_desc_prompt=prompts["ANOMALY_DESC_PROMPT"],
                                       anomaly_title_prompt=prompts["ANOMALY_TITLE_PROMPT"], messages=[],
                                       llm=llm, report={"root cause": cpu + "\n" + evidence}, record={})
            for name in ("initialize_report", "add_diagnosis_labels"):
                method = native_function("multiagents/agents/reporter.py", name, {"time": time}, owner="ReporterAgent")
                method(reporter)
            messages = [call.args[1] for call in llm.change_messages.call_args_list]
            recorded = json.dumps({"messages": messages, "queries": queries, "tools": [cpu, evidence]})
            self.assertNotIn("__WITHHELD_", recorded)
            self.assertIn("stdload1[ins=] = 1.69", json.dumps(messages[0]))
            self.assertEqual(json.loads(cpu)["status"], "missing_data")
            self.assertIn("node_load1", evidence)
            self.assertIn("company_type", evidence)
            self.assertIn("CPU CONTENTION", json.dumps(messages[-1]))
            self.assertIn("workload", queries)
            self.assertIn("slow query", queries)


class NativeAuditTests(unittest.TestCase):
    def test_native_defects_are_reproduced_without_modification(self):
        detector, _, _ = native_helpers()
        result = detector_audit(detector)
        self.assertFalse(result["temporal_order_changes_score"])
        self.assertIsNotNone(result["top_five_exhausted_score_map"]["error"])

    def test_network_guard_rejects_connections_and_dns(self):
        for event in ["socket.connect", "socket.getaddrinfo", "http.client.connect", "urllib.Request"]:
            with self.assertRaisesRegex(RuntimeError, "forbidden"):
                block_network(event, ())


if __name__ == "__main__":
    unittest.main()
