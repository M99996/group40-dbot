"""Check diagnostic input and scoring boundaries without network."""

import ast
import bdb
from contextlib import redirect_stdout
import copy
from datetime import datetime, timedelta
import hashlib
import io
import json
import os
from pathlib import Path
import re
import runpy
from string import Template
import subprocess
import sys
import tempfile
import time
from types import SimpleNamespace
import unittest
from unittest.mock import AsyncMock, Mock, patch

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


METRIC_DATA = runpy.run_path(str(SOURCE / "prometheus_service_docker/metric_data.py"))
CPU_MODE_METRICS = METRIC_DATA["CPU_MODE_METRICS"]
ALERT_CONTEXT = runpy.run_path(str(SOURCE / "multiagents/prompt_templates/alert_context.py"))
NO_RECORDED_ALERTS = ALERT_CONTEXT["NO_RECORDED_ALERTS"]
add_no_alert_notice = ALERT_CONTEXT["add_no_alert_notice"]
DATABASE_EVIDENCE = runpy.run_path(str(SOURCE / "multiagents/tools/database_evidence.py"))
format_recorded_database_evidence = DATABASE_EVIDENCE["format_recorded_database_evidence"]
DATABASE_EVIDENCE_HEADING = DATABASE_EVIDENCE["DATABASE_EVIDENCE_HEADING"]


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
                         format_recorded_database_evidence=format_recorded_database_evidence,
                         CPU_MODE_METRICS=CPU_MODE_METRICS,
                         record_metric_observations=METRIC_DATA["record_metric_observations"],
                         prometheus_metrics={key: [row["query"] for row in value] if isinstance(value, list)
                                             else value["query"] for key, value in config.items()},
                         fetch_expert_kb_names=lambda: ["CpuExpert"], search_docs=search,
                         DIAGNOSTIC_RESULTS_PATH=str(root), current_diag_time=charts.name,
                         generate_prometheus_chart_content=lambda *args, **kwargs: "")
            for name in ("get_workload_sqls", "get_slow_queries", "obtain_values_of_metrics", "processed_values"):
                native_function("multiagents/tools/metrics.py", name, scope)
            for name in ("_recorded_metric_summaries", "_match_metric_knowledge", "metric_analysis_results",
                         "workload_analysis_results", "slow_query_analysis_results"):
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
    def test_slow_sql_survives_empty_knowledge_retrieval(self):
        source = "multiagents/tools/metric_monitor/anomaly_analysis.py"
        search = Mock(return_value=[])
        summarize = native_function(source, "slow_query_analysis_results", dict(
            LANGUAGE="en", get_slow_queries=lambda _: ["SELECT 42"], search_docs=search,
        ))
        evidence, knowledge = summarize("query", "QueryExpert", "0")
        self.assertIn("SELECT 42", evidence)
        self.assertEqual(knowledge, [])
        search.assert_called_once_with("slow query", knowledge_base_name="QueryExpert", top_k=2, score_threshold=0.4)

    def test_recorded_database_evidence_distinguishes_missing_invalid_and_empty(self):
        def parsed(case):
            return json.loads(format_recorded_database_evidence(case).splitlines()[1])

        absent = parsed({})
        for field in ("execution_plans", "existing_indexes"):
            self.assertEqual(absent[field]["status"], "missing_data")
        case = {"execution_plans": [{"sql": "SELECT 42", "plan": {"Node Type": "Result"}}], "existing_indexes": [],
                "database_evidence_context": {"plan_kind": "estimated", "source_label": "__WITHHELD_REFERENCE__"}}
        evidence = parsed(case)
        self.assertEqual(evidence["execution_plans"]["entries"], case["execution_plans"])
        self.assertEqual(evidence["existing_indexes"], {"status": "available", "entries": []})
        self.assertEqual(evidence["context"], {"plan_kind": "estimated"})
        self.assertEqual(parsed({"existing_indexes": ["not a catalog row"]})["existing_indexes"]["status"], "invalid_data")

    def test_index_advisor_reports_missing_workload_and_uses_a_read_only_connection(self):
        source = "multiagents/tools/index_advisor/api.py"
        connector, connect = Mock(), Mock()
        connect.return_value = connector
        settings = {"dbname": "configured"}
        workload = Mock(return_value=[])
        scope = dict(ast=ast, json=json, get_workload_statistics=workload, POSTGRESQL_CONFIG=settings,
                     PostgresDatabaseConnector=connect, advisor="db2advis",
                     selec_com=SimpleNamespace(get_columns_from_db=Mock(return_value=([], [], {}))),
                     get_index_result=Mock(return_value=(["table#column"], 20, 10)))
        advise = native_function(source, "optimize_index_selection", scope)
        self.assertEqual(json.loads(advise(0, 5))["status"], "missing_data")
        connect.assert_not_called()
        workload.return_value = [{"dbname": "recorded", "sql": "SELECT 42", "calls": 1}]
        result = json.loads(advise(0, 5))
        connect.assert_called_once_with({"postgresql": {"dbname": "recorded"}}, autocommit=True, readonly=True)
        connector.close.assert_called_once()
        self.assertEqual(result["recommended_indexes"][0]["indexes"], ["table#column"])
        self.assertEqual(settings, {"dbname": "configured"})

    def test_index_evaluation_only_cleans_up_hypothetical_indexes(self):
        base = "multiagents/tools/index_advisor/index_selection"
        constructor = native_function(f"{base}/selection_algorithms/selection_algorithm.py", "__init__",
                                      dict(logging=Mock(), CostEvaluation=Mock()), owner="SelectionAlgorithm")
        instance, connector = SimpleNamespace(), Mock()
        constructor(instance, connector, {})
        self.assertEqual(connector.mock_calls, [])

        make_plan = native_function(f"{base}/selection_utils/postgres_dbms.py", "get_ind_plan", {},
                                    owner="PostgresDatabaseConnector")
        connector.exec_fetch.return_value = ([{"Plan": {"Total Cost": 10}}],)
        with self.assertRaisesRegex(ValueError, "hypothetical"):
            make_plan(connector, "SELECT 42", [], mode="real")
        self.assertEqual(connector.mock_calls, [])
        self.assertEqual(make_plan(connector, "SELECT 42", []), {"Total Cost": 10})
        connector.drop_hypo_indexes.assert_called_once()
        connector.drop_indexes.assert_not_called()

    def test_alert_free_retrieval_uses_recorded_metric_names_and_exposes_measurements(self):
        _, lookup, _ = native_helpers()
        search = Mock(return_value=[SimpleNamespace(metadata={"desc": "A possible mechanism."})])
        case = {
            "alerts": [], "workload": {}, "exceptions": {"cpu": {"node_load1": [2.0, 3.0]}},
            "metric_series": {"cpu_iowait": {"values": [0.05, 1.66], "timestamps": [0, 5],
                                             "time_basis": "seconds_since_first_source_sample", "unit": "percent"}},
        }
        scope = dict(anomaly=case, lookup_recorded_metric=lookup, search_docs=search, LANGUAGE="en",
                     json=json, copy=copy, CPU_MODE_METRICS=CPU_MODE_METRICS,
                     record_metric_observations=METRIC_DATA["record_metric_observations"],
                     prometheus_metrics={"cpu_metrics": ['node_load1{instance="local"}']},
                     get_workload_sqls=lambda _: {})
        path = "multiagents/tools/metric_monitor/anomaly_analysis.py"
        for name in ("_recorded_metric_summaries", "_match_metric_knowledge", "metric_analysis_results",
                     "workload_analysis_results"):
            native_function(path, name, scope)
        evidence, charts, knowledge = scope["metric_analysis_results"]("cpu", "CpuExpert", "", "0", False, "0", "5")
        evidence_line = evidence.splitlines()[0].removeprefix("Recorded metric summaries: ")
        metrics = {row["metric"]: row for row in json.loads(evidence_line)}
        self.assertEqual(set(metrics), {"node_load1", "cpu_iowait"})
        self.assertEqual(metrics["cpu_iowait"]["maximum"], 1.66)
        self.assertEqual(metrics["cpu_iowait"]["unit"], "percent")
        self.assertEqual(metrics["node_load1"]["sample_count"], 2)
        self.assertIn("General diagnostic knowledge", evidence)
        self.assertEqual(charts, [])
        self.assertEqual(len(knowledge), 1)
        workload, knowledge = scope["workload_analysis_results"]("cpu", "CpuExpert", "0")
        self.assertIn("No SQL workload was recorded", workload)
        self.assertEqual(knowledge, [])
        search.assert_called_once_with("['node_load1', 'cpu_iowait']", knowledge_base_name="CpuExpert",
                                       top_k=2, score_threshold=0.4)
        self.assertEqual(case["alerts"], [])

    def test_solver_prompt_fills_zero_based_window_in_role_and_action_example(self):
        render = native_function("multiagents/agents/solver.py", "_fill_prompt_template",
                                 dict(Template=Template, json=json, List=list, NO_RECORDED_ALERTS=NO_RECORDED_ALERTS),
                                 owner="SolverAgent")
        agent = SimpleNamespace(start_time=0, end_time=115, alert_str="", name="CpuExpert", language="en", tools={},
                                alert_dict=[],
                                role_description="Inspect ${start_time} through ${end_time}.",
                                prompt_template='Action Input: {"start_time": ${start_time}, "end_time": ${end_time}}',
                                tool_matcher=Mock(**{"query.return_value": {}}), memory=Mock())
        self.assertEqual(render(agent), 'Action Input: {"start_time": 0, "end_time": 115}')
        self.assertEqual(agent.role_description, "Inspect 0 through 115.")

    def test_role_assignment_uses_case_metrics_and_preserves_model_priority(self):
        config = yaml.safe_load((SOURCE / "multiagents/agent_conf/config.yaml").read_text(encoding="utf-8"))
        role_config = next(agent for agent in config["agents"] if agent["agent_type"] == "role_assigner")
        self.assertNotIn("given alert", role_config["role_description"])
        with patch.object(sys, "argv", ["run_diagnose.py", "--anomaly_file", "input.json"]):
            cli = runpy.run_path(str(SOURCE / "multiagents/our_argparse.py"))
        default_limit = cli["args"].max_hired_experts
        self.assertEqual(default_limit, 3)
        role_assign = native_function(
            "multiagents/environments/dba.py", "role_assign",
            dict(List=list, BaseAgent=object, DEFAULT_MAX_HIRED_EXPERTS=default_limit,
                 AGENT_TYPES=SimpleNamespace(ROLE_ASSIGNMENT="role", SOLVER="solver")),
            owner="DBAEnvironment")
        forward_role = native_function(
            "multiagents/environments/role_assigner/role_description.py", "step",
            dict(List=list, RoleAssignerAgent=object, CriticAgent=object, NO_RECORDED_ALERTS=NO_RECORDED_ALERTS,
                 DEFAULT_MAX_HIRED_EXPERTS=default_limit),
            owner="DescriptionAssigner")
        role_source = "multiagents/agents/role_assigner.py"
        route = native_function(role_source, "step",
                                dict(bdb=bdb, json=json, RoleAssignerMessage=object,
                                     DEFAULT_MAX_HIRED_EXPERTS=default_limit), owner="RoleAssignerAgent")
        parse_experts = native_function(role_source, "parse_expert_names", dict(re=re), owner="RoleAssignerAgent")
        render_role = native_function("multiagents/agents/base.py", "get_all_prompts", dict(Template=Template),
                                      owner="BaseAgent")
        render_expert = native_function(
            "multiagents/agents/solver.py", "_fill_prompt_template",
            dict(Template=Template, json=json, List=list, NO_RECORDED_ALERTS=NO_RECORDED_ALERTS),
            owner="SolverAgent")
        extract_alert = native_function(
            "multiagents/environments/dba.py", "extract_alert_info",
            dict(re=re, json=json, parser=parser, datetime=datetime, tz=tz, timedelta=timedelta, time=time))
        original = json.loads((SOURCE / "test_cases/testing_cases_2.json").read_bytes())
        recorded_text, recorded_alert = extract_alert(original["alerts"][0])
        case = {
            "description": "__WITHHELD_ROLE_DESCRIPTION__", "labels": ["__WITHHELD_ROLE_LABEL__"],
            "exceptions": {"cpu": {"node_load1": [2.0, 51.11]}},
            "metric_series": {
                "cpu_usage": {"unit": "percent", "values": [40.0, 85.67], "timestamps": [0, 5],
                              "source_column": "__WITHHELD_METRIC_METADATA__"},
                "cpu_iowait": {"unit": "percent", "values": []},
            },
        }
        for alerts, alert_text, evidence, limit in (([], "", case, default_limit),
                                                    ([recorded_alert], recorded_text, case, 2),
                                                    ([], "", {}, default_limit)):
            with self.subTest(has_alerts=bool(alerts), has_metrics=bool(evidence), limit=limit):
                metric_scope = dict(anomaly=dict(evidence, alerts=alerts),
                                    lookup_recorded_metric=METRIC_DATA["lookup_recorded_metric"],
                                    flatten_metric_values=METRIC_DATA["flatten_metric_values"])
                analysis_source = "multiagents/tools/metric_monitor/anomaly_analysis.py"
                native_function(analysis_source, "_recorded_metric_summaries", metric_scope)
                summarize_metrics = native_function(analysis_source, "role_assignment_metric_summaries", metric_scope)

                assigner = SimpleNamespace(alert_dict=alerts, alert_str=alert_text)
                assigner.step = lambda **kwargs: forward_role(assigner, **kwargs)
                llm = Mock()
                llm._construct_messages.side_effect = lambda prompt: [{"role": "user", "content": prompt}]
                llm.parse.return_value = {"content": "1. WorkloadExpert\n2. queryexpert\n3. IoExpert\n"
                                                     "4. WorkloadExpert\n5. FakeCpuExpert\n6. DiskExpert"}
                role_agent = SimpleNamespace(name=role_config["name"], llm=llm, max_retry=1,
                                             role_description=role_config["role_description"],
                                             prompt_template=role_config["prompt_template"],
                                             user_select_experts=lambda names, _: names)
                role_agent.step = lambda *args, **kwargs: route(role_agent, *args, **kwargs)
                role_agent.get_all_prompts = lambda **kwargs: render_role(role_agent, **kwargs)
                role_agent.parse_expert_names = lambda *args, **kwargs: parse_experts(role_agent, *args, **kwargs)
                expert_names = ["DiskExpert", "IoExpert", "WorkloadExpert", "CpuExpert", "QueryExpert"]
                environment = SimpleNamespace(
                    role_assigner=assigner,
                    agents={"role": [role_agent], "solver": [SimpleNamespace(name=name) for name in expert_names]})
                with patch.dict(sys.modules, {"multiagents.tools.metric_monitor.anomaly_analysis":
                                              SimpleNamespace(role_assignment_metric_summaries=summarize_metrics)}):
                    selected = role_assign(environment, alert_info=alert_text, max_hired_experts=limit)
                self.assertEqual([expert.name for expert in selected], ["WorkloadExpert", "QueryExpert", "IoExpert"][:limit])
                rendered_role = llm.change_messages.call_args.args[1][0]["content"]
                self.assertIn(f"select 1 to {limit} experts", rendered_role)
                self.assertIn("most relevant first", rendered_role)
                self.assertNotIn("__WITHHELD_", rendered_role)
                metric_text = rendered_role.split("## Recorded metrics for this case\n", 1)[1].split("\n\n", 1)[0]
                if evidence:
                    metrics = {row["metric"]: row for row in json.loads(metric_text)}
                    self.assertEqual(set(metrics), {"cpu_usage", "node_load1"})
                    self.assertEqual(metrics["cpu_usage"]["maximum"], 85.67)
                    self.assertEqual(metrics["cpu_usage"]["unit"], "percent")
                    self.assertEqual(metrics["node_load1"]["maximum"], 51.11)
                else:
                    self.assertEqual(metric_text, "No usable recorded metric samples were available.")
                solver = SimpleNamespace(
                    alert_dict=alerts, alert_str=alert_text, start_time=0, end_time=115, name="CpuExpert",
                    language="en", tools={}, role_description="", tool_matcher=Mock(**{"query.return_value": {}}),
                    memory=Mock(), prompt_template=config["prompts"]["expert_agent_format_prompt"])
                for prompt in (rendered_role, render_expert(solver)):
                    self.assertNotIn("The anomaly alert is:", prompt)
                    if alerts:
                        self.assertIn(recorded_text, prompt)
                        self.assertNotIn(NO_RECORDED_ALERTS, prompt)
                    else:
                        self.assertIn(NO_RECORDED_ALERTS, prompt)
                self.assertEqual((solver.alert_dict, solver.alert_str), (alerts, alert_text))

    def test_report_prompts_only_add_missing_alert_notice_to_empty_cases(self):
        for task, name in (("refine_root_cause", "update_diagnosis"), ("refine_solution", "update_solutions")):
            render = native_function(
                "multiagents/agents/reporter.py", name, dict(time=time, json=json, add_no_alert_notice=add_no_alert_notice),
                owner="ReporterAgent")
            for alerts in ([], [{"alert_name": "existing"}]):
                with self.subTest(task=task, has_alerts=bool(alerts)):
                    llm = Mock()
                    llm.parse.return_value = {"content": "Reviewed."}
                    reporter = SimpleNamespace(
                        language="en", alert_dict=alerts, llm=llm, name="ChiefDBA", role_description="", messages=[],
                        report={"root cause": "Expert evidence.", "solutions": "Suggested checks."},
                        enable_feedback=lambda: False)
                    render(reporter)
                    prompt = llm.change_messages.call_args.args[1][-1]["content"]
                    self.assertEqual(prompt.startswith(NO_RECORDED_ALERTS), not alerts)
                    llm.parse.assert_called_once_with(role="ChiefDBA", task=task)

    def test_final_analysis_receives_tool_observations_even_when_summaries_omit_them(self):
        detector, lookup, _ = native_helpers()
        fixture = {
            "alerts": [], "exceptions": {"node_load1": [43.78, 51.11], "node_procs_running": [33.0, 74.0]},
            "metric_series": {"cpu_usage": {"values": [2.813, 45.104], "timestamps": [0, 5], "unit": "percent"}},
        }
        with tempfile.TemporaryDirectory(dir=ROOT / "results/private") as temporary:
            scope = dict(anomaly=fixture, lookup_recorded_metric=lookup, LANGUAGE="en",
                         json=json, copy=copy, np=np, os=os, re=re, hashlib=hashlib,
                         CPU_MODE_METRICS=CPU_MODE_METRICS, search_docs=Mock(return_value=[]),
                         prometheus_metrics={"cpu_metrics": ["node_load1", "node_procs_running"],
                                             "cpu_usage": "cpu_usage", "memory_usage": "memory_usage"},
                         detect_anomalies=detector, DIAGNOSTIC_RESULTS_PATH=temporary, current_diag_time="charts",
                         record_metric_observations=METRIC_DATA["record_metric_observations"],
                         generate_prometheus_chart_content=lambda *args, **kwargs: "")
            path = "multiagents/tools/metric_monitor/anomaly_analysis.py"
            for name in ("_recorded_metric_summaries", "_match_metric_knowledge", "metric_analysis_results"):
                native_function(path, name, scope)
            monitor = native_function("multiagents/tools/metric_monitor/api.py", "whether_is_abnormal_metric", scope)
            with METRIC_DATA["capture_metric_observations"]() as facts:
                for _ in range(2):
                    scope["metric_analysis_results"]("cpu", "CpuExpert", "", "0", False, "0", "5")
                self.assertEqual(json.loads(monitor(0, 5, "cpu_usage"))["metric"], "cpu_usage")
                self.assertEqual(json.loads(monitor(0, 5, "memory_usage"))["status"], "missing_data")
            self.assertEqual(len(facts), 5)
            with METRIC_DATA["capture_metric_observations"]() as next_facts:
                self.assertEqual(json.loads(monitor(0, 5, "unknown_probe"))["status"], "unknown_metric")
                self.assertEqual(json.loads(monitor(0, 5, ["cpu_usage"]))["status"], "invalid_metric_name")
                self.assertEqual([entry["metric"] for entry in next_facts], ["unknown_probe", None])
            self.assertEqual(len(facts), 5)

        llm = Mock()
        llm._construct_messages.side_effect = lambda prompt: [{"role": "user", "content": prompt}]
        llm.parse.side_effect = [{"content": "The expert summary omitted the load and process figures."},
                                 {"content": "Root cause undetermined."}]
        reporter = SimpleNamespace(language="en", role_description="", name="ChiefDBA", llm=llm,
                                   alert_dict=[],
                                   enable_feedback=lambda: False,
                                   record={"topMetrics": [], "anomalyAnalysis": {}, "brainstorming": {"messages": []}},
                                   report={"root cause": "", "solutions": "", "diagnosis process": ""},
                                   add_diagnosis_labels=Mock(), update_solutions=Mock())
        refine = native_function("multiagents/agents/reporter.py", "update_diagnosis",
                                 dict(time=time, json=json, add_no_alert_notice=add_no_alert_notice),
                                 owner="ReporterAgent")
        reporter.update_diagnosis = lambda observations, evidence: refine(reporter, observations, evidence)
        expert = SimpleNamespace(name="QueryExpert", metric_observations=facts,
                                 review_step=AsyncMock(return_value={"content": "CPU missing.", "role": "assistant"}))
        environment = SimpleNamespace(
            reporter=reporter, task_description="Diagnose.",
            decision_maker=SimpleNamespace(astep=AsyncMock(return_value=[
                {"root cause": "Cause undetermined.", "solutions": "", "diagnosis process": [],
                 "sender": expert.name, "topMetrics": []}
            ])))
        diagnose = native_function(
            "multiagents/environments/dba.py", "decision_making",
            dict(List=list, BaseAgent=object, SolverMessage=object, re=re, time=time, json=json, set_cur_task=Mock(),
                 add_no_alert_notice=add_no_alert_notice, format_recorded_database_evidence=format_recorded_database_evidence,
                 anomaly={"execution_plans": [{"sql": "SELECT 42", "plan": {"Node Type": "Result"}}]},
                 DIAGNOSIS_SUMMARY_PROMPT="Summarize {diagnosis_messages}."), owner="DBAEnvironment")
        # The mocked awaits finish immediately, without opening an event loop.
        with redirect_stdout(io.StringIO()), self.assertRaises(StopIteration):
            diagnose(environment, [expert], [], "", None).send(None)
        llm.parse.assert_called_with(role="ChiefDBA", task="refine_root_cause")
        message = llm.change_messages.call_args.args[1][-1]["content"]
        self.assertTrue(message.startswith(NO_RECORDED_ALERTS))
        self.assertTrue(llm.change_messages.call_args_list[0].args[1][-1]["content"].startswith(NO_RECORDED_ALERTS))
        observations = json.loads(message.split("## Metric tool observations\n", 1)[1].splitlines()[0])
        self.assertEqual(observations, facts)
        database = json.loads(message.split(DATABASE_EVIDENCE_HEADING + "\n", 1)[1].splitlines()[0])
        self.assertEqual(database["execution_plans"]["entries"][0]["sql"], "SELECT 42")
        self.assertEqual(database["existing_indexes"]["status"], "missing_data")
        maximums = {row["metric"]: row["maximum"] for row in observations if "maximum" in row}
        self.assertEqual(maximums["node_load1"], 51.11)
        self.assertEqual(maximums["node_procs_running"], 74.0)
        self.assertIn("Review every key metric", message)
        self.assertIn("even when the root cause remains uncertain", message)
        self.assertIn("Attribute missing data only to the metric named", message)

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
