"""Exercise the actual metric tool without calling a language model."""

import json
import sys
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0, str(Path.cwd()))
from multiagents.tools.metric_monitor import api

old = json.loads(api.whether_is_abnormal_metric(0, 0, "cpu_usage", enable_prometheus=False))
assert old["status"] == "missing_data" and old["is_abnormal"] is None
assert old["alert_observations"][0]["percent"] == 99
with patch.dict(api.anomaly, {"metric_series": {"cpu_usage": {
        "values": list(range(20)), "timestamps": list(range(100, 120)),
        "unit": "percent", "source": "integration_test"}}}):
    normal = json.loads(api.whether_is_abnormal_metric(100, 119, "cpu_usage", enable_prometheus=False))
    assert normal["status"] == "normal" and normal["is_abnormal"] is False
with patch.dict(api.anomaly, {"metric_series": {"cpu_usage": {
        "values": [90] * 20, "unit": "percent", "source": "integration_test"}}}):
    abnormal = json.loads(api.whether_is_abnormal_metric(100, 119, "cpu_usage", enable_prometheus=False))
    assert abnormal["status"] == "abnormal" and abnormal["is_abnormal"] is True
print(json.dumps({"legacy_missing_status": old, "normal_status": normal["status"],
                  "detector_abnormal_status": abnormal["status"], "llm_calls": 0}, indent=2))
