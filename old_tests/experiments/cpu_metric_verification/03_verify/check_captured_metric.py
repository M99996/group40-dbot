"""Verify that native diagnosis consumes the newly recorded CPU series."""

import json
import sys
from pathlib import Path
sys.path[:0] = [str(Path.cwd()), str(Path(__file__).resolve().parents[2])]
from result_paths import CPU_VERIFY_RESULTS
from multiagents.tools.metric_monitor import api

result = json.loads(api.whether_is_abnormal_metric(0, 0, "cpu_usage", enable_prometheus=False))
assert result["status"] in ("normal", "abnormal")
assert result["source"] == "prometheus" and result["unit"] == "percent"
assert result["sample_count"] >= 10 and result["scope"] == "docker_desktop_linux_vm"
assert result["is_abnormal"] is not None
assert Path(result["chart"].removeprefix("[chart] ")).is_file()
CPU_VERIFY_RESULTS.mkdir(parents=True, exist_ok=True)
(CPU_VERIFY_RESULTS / "captured-metric-native-check.json").write_text(
    json.dumps(result, indent=2) + "\n", encoding="utf-8")
print(json.dumps(result, indent=2))
