"""Exercise native imports and recorded-metric processing without LLM calls."""

import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path.cwd()))
from multiagents.multiagents import MultiAgents
from multiagents.tools.metrics import anomaly, processed_values
from multiagents.tools.metric_monitor.anomaly_detection import detect_anomalies
import numpy as np
from configs import DIAGNOSTIC_RESULTS_PATH
from multiagents.tools.metrics import current_diag_time
from multiagents.tools.metric_monitor.api import whether_is_abnormal_metric
from prometheus_service_docker.prometheus_abnormal_metric import prometheus_metrics
from multiagents.our_argparse import args

series = next(values for values in anomaly["exceptions"].values() if isinstance(values, list) and values)
statistic, abnormal = detect_anomalies(np.asarray(series))
summary = processed_values(series)
assert "1.0" in processed_values([1.0])
Path(DIAGNOSTIC_RESULTS_PATH, current_diag_time).mkdir(parents=True, exist_ok=True)
metric_name = next(iter(anomaly["exceptions"]))
tool_result = whether_is_abnormal_metric(0, 0, metric_name=metric_name, enable_prometheus=False)
assert Path(DIAGNOSTIC_RESULTS_PATH, current_diag_time, metric_name + ".html").exists()
agents, model_type = MultiAgents.from_task(args.agent_conf_name, args)
assert agents.environment is not None
print(json.dumps({"native_pipeline_import": True,
                  "metric_count": len(anomaly["exceptions"]),
                  "first_series_length": len(series), "abnormal": bool(abnormal),
                  "statistic": float(statistic), "summary": summary,
                  "metric_tool": metric_name, "metric_tool_result": tool_result,
                  "short_series_regression": True,
                  "native_agent_construction": True, "configured_model": model_type}))
