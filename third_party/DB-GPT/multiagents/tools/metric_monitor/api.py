import hashlib
import logging
import os
import re

from configs import DIAGNOSTIC_RESULTS_PATH
from multiagents.tools.database_evidence import format_recorded_database_evidence
from multiagents.tools.metric_monitor.anomaly_detection import detect_anomalies
from multiagents.tools.metrics import *
from multiagents.tools.metric_monitor.anomaly_analysis import (
    metric_analysis_results,
    slow_query_analysis_results,
    workload_analysis_results
)
from multiagents.utils.markdown_format import generate_prometheus_chart_content
from prometheus_service_docker.prometheus_abnormal_metric import prometheus_metrics
from server.knowledge_base.kb_doc_api import search_docs, fetch_expert_kb_names
from multiagents.initialization import LANGUAGE
from prometheus_service_docker.metric_data import lookup_recorded_metric, record_metric_observations

FUNCTION_DEFINITION = {
    "whether_is_abnormal_metric": {
        "name": "whether_is_abnormal_metric",
        "description": "检测是否存在异常指标。" if LANGUAGE == "zh"
        else "Check a recorded metric. Return normal, abnormal, or missing_data explicitly. "
             "Alert-only observations are separate evidence and are not measured time series.",
        "parameters": {'type': 'object', 'properties': {}}
    },
    "match_diagnose_knowledge": {
        "name": "match_diagnose_knowledge",
        "description": "在诊断知识库中搜索相关的故障诊断知识。" if LANGUAGE == "zh"
        else "search the relevant diagnosis knowledge from diagnosis knowledge base.",
        "parameters": {'type': 'object', 'properties': {}}
    }
}

# can be removed
def whether_is_abnormal_metric(
        start_time: int,
        end_time: int,
        metric_name: str = "cpu_usage",
        diag_id: str = "",
        enable_prometheus: bool = True):
    if not isinstance(metric_name, str) or not metric_name.strip():
        observation = {"metric": None, "status": "invalid_metric_name", "is_abnormal": None}
        record_metric_observations([observation])
        return json.dumps(observation, ensure_ascii=False)
    metric_name = metric_name.strip()
    if metric_name in prometheus_metrics and isinstance(prometheus_metrics[metric_name], str):
        metric_query = prometheus_metrics[metric_name]
    elif metric_name in anomaly["exceptions"] or metric_name in anomaly.get("metric_series", {}):
        # Recorded cases also expose raw metric names without a PromQL alias.
        metric_query = metric_name
    else:
        observation = {"metric": metric_name, "status": "unknown_metric", "is_abnormal": None}
        record_metric_observations([observation])
        return json.dumps(observation, ensure_ascii=False)

    # read metric values from the anomaly file
    observation = lookup_recorded_metric(anomaly, metric_name, metric_query)
    metric_values = observation.pop("values")
    timestamps = observation.pop("timestamps", [])
    observation["is_abnormal"] = None
    if observation["status"] != "available":
        record_metric_observations([observation])
        return json.dumps(observation, ensure_ascii=False)
    if len(metric_values) < 2:
        observation.update(status="insufficient_data",
                           reason="At least two observations are required by the detector.")
        record_metric_observations([observation])
        return json.dumps(observation, ensure_ascii=False)
    statistic, is_abnormal = detect_anomalies(np.array(metric_values))
    observation.update(status="abnormal" if bool(is_abnormal) else "normal",
                       is_abnormal=bool(is_abnormal), detector="upstream_ks",
                       statistic=float(statistic), minimum=min(metric_values),
                       maximum=max(metric_values), mean=float(np.mean(metric_values)))

    # draw the metric chart
    chart_metric_values = [[timestamps[i] if timestamps else i, str(value)]
                           for i, value in enumerate(metric_values)]

    chart_content = generate_prometheus_chart_content(metric_name, chart_metric_values, x_label_format="%H:%M",
                                                      size=(400, 225))

    chart_name = metric_name
    if not re.fullmatch(r"[A-Za-z0-9_-]{1,100}", metric_name):
        chart_name = "metric-" + hashlib.sha256(metric_name.encode("utf-8")).hexdigest()[:16]
    chart_path = f"{DIAGNOSTIC_RESULTS_PATH}/{current_diag_time}/{chart_name}.html"
    os.makedirs(f"{DIAGNOSTIC_RESULTS_PATH}/{current_diag_time}", exist_ok=True)
    with open(chart_path, "w") as f:
        f.write(chart_content)

    record_metric_observations([observation])
    observation["chart"] = f"[chart] {chart_path}"
    return json.dumps(observation, ensure_ascii=False)


def match_diagnose_knowledge(
        start_time: int,
        end_time: int,
        metric_name: str = "CpuExpert",
        alert_metric: str = "",
        diag_id: str = "",
        enable_prometheus: bool = True):
    agent_name = metric_name.lower()

    candidate_agent_name = str(agent_name.split(" ")[0])
    expert_names = fetch_expert_kb_names()
    kb_name = ""
    for expert_name in expert_names:
        if candidate_agent_name in expert_name.lower():
            kb_name = expert_name
            break
    if kb_name == "":
        logging.error(f"The expert name {candidate_agent_name} is not found in knowledge base!")

    # alerts and metrics
    alert_and_metric_str, abnormal_metric_detailed_values, metrc_knowledge_list = metric_analysis_results(agent_name, kb_name, alert_metric, diag_id, enable_prometheus, start_time, end_time)

    if "network" in agent_name:
        if LANGUAGE == "zh":
            return f"从Prometheus中查找到的与{agent_name}相关的指标是：\n {alert_and_metric_str}"
        else:
            return f"The {agent_name} relevant metric values from Prometheus are:\n {alert_and_metric_str}"

    # slow queries
    slow_queries_str, slow_query_knowledge_list = slow_query_analysis_results(agent_name, kb_name, diag_id)

    # workload
    workload_str, workload_knowledge_list = workload_analysis_results(agent_name, kb_name, diag_id)

    knowledge_str = alert_and_metric_str + workload_str + slow_queries_str + format_recorded_database_evidence(anomaly)
    knowledge_list = metrc_knowledge_list + workload_knowledge_list + slow_query_knowledge_list

    # print(" == knowledge_str == ", knowledge_str)

    return knowledge_str, abnormal_metric_detailed_values, knowledge_list
