import json
import threading
import time
import warnings
import os
from datetime import datetime
import numpy as np
import requests

from prometheus_service_docker.yaml_utils import read_prometheus_metrics_yaml

PROMETHEUS_CONFIG = {
    "api_url": os.environ.get("DBOT_PROMETHEUS_URL", "http://127.0.0.1:9090/"),
    "postgresql_exporter_instance": os.environ.get("DBOT_POSTGRES_EXPORTER_INSTANCE", "localhost:9187"),
    "node_exporter_instance": os.environ.get("DBOT_NODE_EXPORTER_INSTANCE", "localhost:9100")
}

prometheus_metrics = read_prometheus_metrics_yaml(
    config_path=os.path.join(os.path.dirname(__file__), "prometheus_metrics.yaml"),
    node_exporter_instance=PROMETHEUS_CONFIG.get('node_exporter_instance'),
    postgresql_exporter_instance=PROMETHEUS_CONFIG.get(
        'postgresql_exporter_instance'))

TOP_N_METRICS = 5
REQUIRED_METRICS = {"cpu_usage": "percent"}


def query_metric_series(query, start_time, end_time, step=3, unit="unknown"):
    series = {"status": "missing_data", "source": "prometheus", "query": query,
              "unit": unit, "values": [], "timestamps": [], "sample_count": 0,
              "start_time": start_time, "end_time": end_time, "step_seconds": step}
    try:
        response = prometheus("api/v1/query_range", {
            "query": query, "start": start_time, "end": end_time, "step": step})
        if response.get("status") != "success":
            raise ValueError("Prometheus returned an unsuccessful query response.")
        results = response.get("data", {}).get("result", [])
        if not results:
            series["reason"] = "Prometheus returned no time series for the requested interval."
            return series
        if len(results) != 1:
            series.update(status="ambiguous_series",
                          reason="The query returned multiple series; select a unique target or aggregate explicitly.")
            return series
        samples = results[0].get("values", [])
        if not samples:
            series["reason"] = "Prometheus returned an empty time series."
            return series
        timestamps = [float(timestamp) for timestamp, _ in samples]
        values = [float(value) for _, value in samples]
        if not np.all(np.isfinite(values)) or not np.all(np.isfinite(timestamps)):
            series.update(status="invalid_data", reason="Prometheus returned non-finite samples.")
            return series
        series.update(status="available", timestamps=timestamps, values=values,
                      sample_count=len(values), labels=results[0].get("metric", {}))
    except (requests.RequestException, ValueError, TypeError, KeyError) as error:
        series.update(status="collection_error",
                      reason="Prometheus collection failed: " + type(error).__name__)
    return series


def collect_required_metric_series(start_time, end_time):
    return {name: query_metric_series(prometheus_metrics[name], start_time, end_time, unit=unit)
            for name, unit in REQUIRED_METRICS.items()}


def collect_metric_snapshot(start_time, end_time, groups=("cpu", "io", "memory", "network")):
    required = collect_required_metric_series(start_time, end_time)
    return {"metric_series": required,
            "exceptions": obtain_exceptions_in_times(start_time, end_time, groups, required)}


def obtain_values_of_metrics(start_time, end_time, metrics):
    required_values = {}
    for metric in metrics:
        series = query_metric_series(metric, start_time, end_time)
        if series['status'] == 'available':
            required_values[metric.split('{')[0]] = series['values']
    return required_values


def processed_values(data):
    if data == []:
        raise Exception("No metric values found for the given time range")

    # compute processed values for the metric
    # max (reserve two decimal places)
    max_value = round(np.max(np.array(data)), 2)
    # min
    min_value = round(np.min(np.array(data)), 2)
    # mean
    mean_value = round(np.mean(np.array(data)), 2)
    # deviation
    deviation_value = round(np.std(np.array(data)), 2)
    # evenly sampled 10 values (reserve two decimal places)
    evenly_sampled_values = [
        round(
            data[i],
            2) for i in range(
            0,
            len(data),
            max(1, len(data) // 10))]

    # describe the above five values in a string
    return f"the max value is {max_value}, the min value is {min_value}, the mean value is {mean_value}, the deviation value is {deviation_value}, and the evenly_sampled_values are {evenly_sampled_values}."


def prometheus(url, params):
    response = requests.get(
        url=PROMETHEUS_CONFIG['api_url'].rstrip('/') + '/' + url.lstrip('/'),
        params=params, timeout=15)
    response.raise_for_status()
    return response.json()


def detect_anomalies(data, significance_level=0.2):
    # assume the workload is steadily running
    """
    Detects anomalies in the given data using the KS test algorithm.

    Args:
        data (numpy.ndarray): 1-D array of data values.
        significance_level (float): Level of significance for the KS test (default: 0.05).

    Returns:
        numpy.ndarray: Boolean array indicating anomalies (True) and non-anomalies (False).
    """

    sorted_data = np.sort(data)
    n = len(sorted_data)

    # Calculate the expected CDF assuming a normal distribution
    expected_cdf = np.arange(1, n + 1) / n

    # Calculate the empirical CDF
    empirical_cdf = np.searchsorted(sorted_data, sorted_data, side='right') / n

    # Calculate the maximum absolute difference between the expected and
    # empirical CDFs
    ks_statistic = np.max(np.abs(empirical_cdf - expected_cdf))

    # Calculate the critical value based on the significance level and sample
    # size
    critical_value = np.sqrt(-0.1 * np.log(significance_level / 2) / n)

    # pdb.set_trace()

    # Compare the KS statistic with the critical value
    anomalies = np.where(ks_statistic > critical_value, True, False)

    '''
    # Calculate the mean and standard deviation of the data
    anomalies = False

    mean = np.mean(data)
    max_value = np.max(data)

    #print("mean: ", mean)
    #print("max_value: ", max_value)

    if max_value > 2.05 * mean:
        anomalies = True

    '''

    return ks_statistic, anomalies


def obtain_exceptions_in_times(start_time, end_time,
                               groups=('cpu', 'io', 'memory', 'network'), required_series=None):
    exceptions_map = {group: obtain_exceptions_in_times_with_metric_name(start_time, end_time, group)
                      for group in groups}
    required_series = (collect_required_metric_series(start_time, end_time)
                       if required_series is None else required_series)
    for name, series in required_series.items():
        if series['status'] == 'available':
            # Required observations are independent of anomaly ranking.
            exceptions_map.setdefault('cpu', {})[name] = series['values']
    return exceptions_map


def obtain_exceptions_in_times_with_metric_name(
        start_time: int,
        end_time: int,
        metric_name: str = "cpu"):
    metrics_list = prometheus_metrics[f"{metric_name}_metrics"]

    detailed_metrics = obtain_values_of_metrics(
        int(start_time), int(end_time), metrics_list)

    # identify the abnormal metrics
    top5_abnormal_metrics = {}
    top5_abnormal_metrics_map = {}

    for metric_name, metric_values in detailed_metrics.items():
        anomaly_value, is_abnormal = detect_anomalies(np.array(metric_values))
        if is_abnormal:
            # maintain the top 5 abnormal metrics
            if len(top5_abnormal_metrics) < TOP_N_METRICS:
                top5_abnormal_metrics[metric_name] = processed_values(
                    metric_values)
                top5_abnormal_metrics_map[metric_name] = anomaly_value
                # sort top5_abnormal_metrics_map by keys in descending order
            else:
                # identify the min value of top5_abnormal_metrics_map together
                # with the key
                min_abnormal_value = min(top5_abnormal_metrics_map.values())
                # identify the key of min_abnormal_value
                min_abnormal_value_key = list(top5_abnormal_metrics_map.keys())[
                    list(top5_abnormal_metrics_map.values()).index(min_abnormal_value)]

                if anomaly_value > min_abnormal_value:
                    top5_abnormal_metrics[metric_name] = processed_values(
                        metric_values)

                    top5_abnormal_metrics.pop(min_abnormal_value_key)
                    top5_abnormal_metrics_map.pop(min_abnormal_value_key)
                    top5_abnormal_metrics_map[metric_name] = anomaly_value

    exceptions = {}

    for i, metric_name in enumerate(top5_abnormal_metrics):
        if metric_name in detailed_metrics:
            metric_values = detailed_metrics[metric_name]
            exceptions[metric_name] = metric_values
    return exceptions


def fetch_prometheus_metrics(args):
    """
    获取异常时间内的prometheus指标，并保存到新文件中，文件名为时间戳
    :param args:
    :return:
    """

    from configs import DIAGNOSTIC_RESULTS_PATH

    alerts = args.get("alerts", [])

    for alert in alerts:
        # 获取alert的startsAt属性，并将其转换为UTC时间格式
        alert_time = alert.get("startsAt")
        alert_datetime = datetime.fromisoformat(alert_time.replace("Z", "+00:00"))
        if alert_datetime.tzinfo is None:
            raise ValueError("Alert timestamps must include a timezone.")
        start_time = alert_datetime.timestamp() - 60 * 5
        end_time = alert_datetime.timestamp() + 60

        # 调用obtain_exceptions_in_times函数获取在指定时间范围内的异常，并返回结果
        snapshot = collect_metric_snapshot(start_time, end_time)

        # 将获取到的异常结果赋值给alert字典中的exceptions键
        alert.update(snapshot)

    args.update({"alerts": alerts})

    # 将获取到的数据写入到一个新的文件中，文件名为当前的时间戳
    # 检查文件夹是否存在，不存在则创建
    path = DIAGNOSTIC_RESULTS_PATH
    if not os.path.exists(path):
        os.makedirs(path)

    filename = str(int(time.time())) + '.json'
    with open(os.path.join(path, filename), 'w') as f:
        json.dump(args, f)


if __name__ == '__main__':
    test_data = {"receiver": "web\\.hook", "status": "resolved", "alerts": [{"status": "resolved",
                                                                             "labels": {"alertname": "NodeLoadHigh",
                                                                                        "category": "node",
                                                                                        "instance": "172.27.58.65:9100",
                                                                                        "job": "node", "level": "1",
                                                                                        "severity": "WARN"},
                                                                             "annotations": {
                                                                                 "description": "node:ins:stdload1[ins=] = 2.10 > 100%\n",
                                                                                 "summary": "WARN NodeLoadHigh @172.27.58.65:9100 2.10"},
                                                                             "startsAt": "2023-09-19T15:28:49.467858611Z",
                                                                             "endsAt": "2023-09-19T15:30:49.467858611Z",
                                                                             "generatorURL": "http://iZ2ze0ree1kf7ccu4p1vcyZ:9090/graph?g0.expr=node%3Ains%3Astdload1+%3E+1&g0.tab=1",
                                                                             "fingerprint": "ab4787213c7dd319"}],
                 "groupLabels": {"alertname": "NodeLoadHigh"},
                 "commonLabels": {"alertname": "NodeLoadHigh", "category": "node", "instance": "172.27.58.65:9100",
                                  "job": "node", "level": "1", "severity": "WARN"},
                 "commonAnnotations": {"description": "node:ins:stdload1[ins=] = 2.10 > 100%\n",
                                       "summary": "WARN NodeLoadHigh @172.27.58.65:9100 2.10"},
                 "externalURL": "http://iZ2ze0ree1kf7ccu4p1vcyZ:9093", "version": "4",
                 "groupKey": "{}:{alertname=\"NodeLoadHigh\"}", "truncatedAlerts": 0}

    thread = threading.Thread(target=fetch_prometheus_metrics, args=(test_data,))
    thread.start()
    print('========END=======')
    # results = {}
    #
    # # 读取json文件
    # with open("/Users/testing_set_with_workload.json", 'r') as f:
    #     json_data = json.load(f)
    #
    #     # 遍历字典的key,value
    #     for key, value in json_data.items():
    #         start_time = value['start_time']
    #         end_time = value['end_time']
    #         exceptions = obtain_exceptions_in_times(start_time, end_time)
    #         value['exceptions'] = exceptions
    #         results[key] = value
    #
    #
    # # 写入json文件
    # with open("/Users/testing_set_with_workload_new.json", 'w') as f:
    #     f.write(json.dumps(results))
