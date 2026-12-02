"""Verify missing-data semantics and required-metric collection."""

import copy
import json
import sys
from pathlib import Path
from unittest.mock import patch

import requests

ROOT = Path(__file__).resolve().parents[3]
SOURCE = ROOT / "third_party/DB-GPT"
sys.path.insert(0, str(SOURCE))
from prometheus_service_docker.metric_data import lookup_recorded_metric
from prometheus_service_docker import prometheus_abnormal_metric as collector


def test_old_case_reports_missing_series_and_separate_alert_evidence():
    case = json.loads((SOURCE / "test_cases/testing_cases_2.json").read_text(encoding="utf-8"))
    before = copy.deepcopy(case)
    result = lookup_recorded_metric(case, "cpu_usage", collector.prometheus_metrics["cpu_usage"])
    assert result["status"] == "missing_data"
    assert result["sample_count"] == 0
    assert result["alert_observations"][0]["percent"] == 99
    assert result["alert_observations"][0]["verified_by_time_series"] is False
    assert case == before


def test_canonical_series_is_available_with_timestamps_and_units():
    case = {"exceptions": {}, "metric_series": {"cpu_usage": {
        "values": [0, 5, 8], "timestamps": [100, 103, 106],
        "unit": "percent", "source": "prometheus"}}}
    result = lookup_recorded_metric(case, "cpu_usage", "different-instance-promql")
    assert result["status"] == "available"
    assert result["values"] == [0.0, 5.0, 8.0]
    assert result["unit"] == "percent" and result["sample_count"] == 3


def test_legacy_raw_metric_queries_still_resolve():
    case = {"exceptions": {"cpu": {"node_load1": [1, 2, 3]}}}
    result = lookup_recorded_metric(case, 'node_load1{instance="example"}')
    assert result["status"] == "available" and result["values"] == [1, 2, 3]


def test_nonfinite_series_is_not_treated_as_normal():
    result = lookup_recorded_metric(
        {"exceptions": {"cpu": {"cpu_usage": [float("nan"), 1]}}}, "cpu_usage")
    assert result["status"] == "invalid_data" and result["sample_count"] == 0


def test_timestamp_mismatch_is_invalid():
    result = lookup_recorded_metric({"metric_series": {"cpu_usage": {
        "values": [1, 2], "timestamps": [100]}}}, "cpu_usage")
    assert result["status"] == "invalid_data"


def test_collection_failure_is_preserved_without_inventing_values():
    result = lookup_recorded_metric({"metric_series": {"cpu_usage": {
        "values": [], "status": "collection_error", "reason": "HTTPError"}}}, "cpu_usage")
    assert result["status"] == "missing_data"
    assert result["collection_status"] == "collection_error"
    assert result["values"] == []


def test_required_cpu_survives_full_top_five_and_flat_zero_values():
    auxiliary = {f"aux_{i}": [1, 2, 3] for i in range(5)}
    required = {"cpu_usage": {"status": "available", "values": [0, 0, 0]}}
    with patch.object(collector, "obtain_exceptions_in_times_with_metric_name", return_value=auxiliary):
        result = collector.obtain_exceptions_in_times(100, 106, groups=("cpu",), required_series=required)
    assert len(result["cpu"]) == 6
    assert result["cpu"]["cpu_usage"] == [0, 0, 0]


def test_range_response_preserves_real_timestamps():
    payload = {"status": "success", "data": {"result": [
        {"metric": {"instance": "test"}, "values": [[100, "3.5"], [103, "4.5"]]}]}}
    with patch.object(collector, "prometheus", return_value=payload):
        result = collector.query_metric_series("query", 100, 103, unit="percent")
    assert result["status"] == "available"
    assert result["timestamps"] == [100.0, 103.0] and result["values"] == [3.5, 4.5]
    assert result["unit"] == "percent"


def test_empty_query_is_missing_data():
    with patch.object(collector, "prometheus", return_value={"status": "success", "data": {"result": []}}):
        assert collector.query_metric_series("query", 100, 103)["status"] == "missing_data"


def test_failed_http_request_is_collection_error():
    with patch.object(collector, "prometheus", side_effect=requests.HTTPError()):
        assert collector.query_metric_series("query", 100, 103)["status"] == "collection_error"


def test_ambiguous_targets_are_not_silently_collapsed():
    payload = {"status": "success", "data": {"result": [{"values": []}, {"values": []}]}}
    with patch.object(collector, "prometheus", return_value=payload):
        assert collector.query_metric_series("query", 100, 103)["status"] == "ambiguous_series"
