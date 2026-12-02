"""Plot measured CPU samples and the recorded workload phases."""

import json
import sys
from pathlib import Path

if not __package__:
    sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

from result_paths import CPU_CAPTURE_SUMMARY, ROOT

import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt

latest = json.loads(CPU_CAPTURE_SUMMARY.read_text(encoding="utf-8"))
directory = (ROOT / latest["case_path"]).parent
case = json.loads((directory / "case.json").read_text(encoding="utf-8"))
metadata = json.loads((directory / "capture.json").read_text(encoding="utf-8"))
cpu = case["metric_series"]["cpu_usage"]
origin = metadata["phases"]["baseline"]["start"]
fig, ax = plt.subplots(figsize=(9, 4.5), constrained_layout=True)
colors = {"baseline": "#e9edf3", "load": "#fee3d6", "recovery": "#e0efdf"}
for name, interval in metadata["phases"].items():
    ax.axvspan(interval["start"] - origin, interval["end"] - origin,
               color=colors[name], alpha=0.8, label=name.capitalize())
ax.plot([t - origin for t in cpu["timestamps"]], cpu["values"], color="#164f8e",
        linewidth=1.7, marker="o", markersize=3)
ax.set(xlabel="Elapsed time (seconds)", ylabel="Linux VM user CPU (%)",
       title="Measured CPU utilization before, during, and after PostgreSQL load",
       ylim=(0, max(cpu["values"]) * 1.15))
ax.grid(axis="y", alpha=0.25)
ax.legend(loc="upper right", fontsize=9)
fig.savefig(directory / "cpu-utilization.png", dpi=150)
print(directory / "cpu-utilization.png")
