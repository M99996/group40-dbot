"""Run native metric integration checks without an LLM or external network."""

import os
import subprocess
import sys
from pathlib import Path

if not __package__:
    sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

from environment_checks.preflight import ROOT, SOURCE
from prepare_runtime import prepare_runtime, prepare_case
from result_paths import CPU_CAPTURE_SUMMARY, CPU_VERIFY_RESULTS

runtime = prepare_runtime()
environment = os.environ.copy()
environment.update(OPENAI_API_KEY="", DBOT_API_ONLY="1",
                   HF_HUB_OFFLINE="1", TRANSFORMERS_OFFLINE="1", MPLBACKEND="Agg")
old_command = [sys.executable, str(Path(__file__).with_name("check_metric_handling.py")),
               "--anomaly_file", str(SOURCE / "test_cases/testing_cases_2.json")]
subprocess.run(old_command, cwd=runtime, env=environment, check=True, timeout=120)
import json

latest = json.loads(CPU_CAPTURE_SUMMARY.read_text(encoding="utf-8"))
capture = ROOT / latest["case_path"]
destination = CPU_VERIFY_RESULTS / "prepared_input"
destination.mkdir(parents=True, exist_ok=True)
input_path, metadata = prepare_case(capture, destination)
new_command = [sys.executable, str(Path(__file__).with_name("check_captured_metric.py")),
               "--anomaly_file", str(input_path)]
subprocess.run(new_command, cwd=runtime, env=environment, check=True, timeout=120)
print("Native legacy and newly captured metric checks passed; LLM calls: 0.")
