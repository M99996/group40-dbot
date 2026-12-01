"""Resolve recorded metrics without confusing absent observations with normality."""

from contextlib import contextmanager
from contextvars import ContextVar
import math
import re


CPU_MODE_METRICS = ("cpu_usage", "cpu_system_usage", "cpu_idle", "cpu_iowait", "cpu_steal")
_metric_observations = ContextVar("metric_observations", default=None)


@contextmanager
def capture_metric_observations():
    observations = []
    token = _metric_observations.set(observations)
    try:
        yield observations
    finally:
        _metric_observations.reset(token)


def record_metric_observations(observations):
    captured = _metric_observations.get()
    if captured is not None:
        for observation in observations:
            if observation not in captured:
                captured.append(dict(observation))


def flatten_metric_values(case):
    flattened = {}
    for name, value in case.get("exceptions", {}).items():
        if isinstance(value, dict):
            flattened.update(value)
        elif isinstance(value, list):
            flattened[name] = value
    return flattened


def cpu_alert_observations(case):
    observations = []
    for group in case.get("alerts", []):
        events = group.get("alerts", [group]) if isinstance(group, dict) else []
        for event in events:
            description = event.get("annotations", {}).get("description", "")
            if "node:ins:cpu_usage" not in description:
                continue
            match = re.search(r"=\s*([0-9]+(?:\.[0-9]+)?)\s*(?:>|$)", description)
            if match and 0 <= float(match.group(1)) <= 1:
                value = float(match.group(1))
                observations.append({"metric": "node:ins:cpu_usage", "value": value,
                                     "unit": "ratio", "percent": value * 100,
                                     "source": "alert_annotation",
                                     "verified_by_time_series": False})
    return observations


def lookup_recorded_metric(case, metric_name, metric_query=None):
    legacy = flatten_metric_values(case)
    structured = case.get("metric_series", {})
    candidates = [metric_name, metric_name.split("{")[0]]
    if metric_query:
        candidates.extend([metric_query, metric_query.split("{")[0]])
    candidates = list(dict.fromkeys(candidates))
    result = {"metric": metric_name, "status": "missing_data", "values": [],
              "timestamps": [], "sample_count": 0, "source": "recorded_case", "unit": "unknown",
              "reason": "The case does not contain a usable time series for this metric."}
    for key in candidates:
        entry = structured.get(key)
        if isinstance(entry, dict) and not entry.get("values"):
            result["collection_status"] = entry.get("status", "missing_data")
            result["reason"] = entry.get("reason", result["reason"])
        if isinstance(entry, dict) and entry.get("values"):
            result.update(entry)
            result["storage_key"] = key
            break
        if key in legacy and legacy[key]:
            result.update(values=legacy[key], storage_key=key)
            break
    values = result.get("values", [])
    if values:
        try:
            if not isinstance(values, list):
                raise ValueError("Metric values must be stored as an array.")
            numeric = [float(value) for value in values]
            if not all(math.isfinite(value) for value in numeric):
                raise ValueError("A metric contains a non-finite sample.")
            timestamps = result.get("timestamps", [])
            if timestamps and len(timestamps) != len(numeric):
                raise ValueError("Metric timestamps and values have different lengths.")
        except (TypeError, ValueError):
            result.update(status="invalid_data", values=[], sample_count=0,
                          reason="The recorded series contains invalid samples or timestamps.")
        else:
            result.update(status="available", values=numeric, sample_count=len(numeric))
            result.pop("reason", None)
    if metric_name == "cpu_usage":
        result["alert_observations"] = cpu_alert_observations(case)
    return result
