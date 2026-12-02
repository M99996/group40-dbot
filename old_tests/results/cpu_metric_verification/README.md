# CPU metric collection and verification

This separate measurement and metric-handling experiment is now grouped by
step. It is not another completed model diagnosis or a reconstruction of the
2023 case-2 CPU event.

| Step | Contents |
| --- | --- |
| [01_prepare/](01_prepare/) | Capture-service startup log and saved regression tests |
| [02_capture/](02_capture/) | Capture log, [summary](02_capture/latest-cpu-capture.json), and measured cases |
| [02_capture/cases/](02_capture/cases/) | Timestamped case, capture settings, raw CPU counters, and chart |
| [03_verify/](03_verify/) | Native tool output, integration log, summary, and prepared input |
| [04_analysis/结果分析.txt](04_analysis/结果分析.txt) | Purpose, procedure, results, and limitations in Chinese |
| [relocation.json](relocation.json) | Original/current paths and hashes |
| [04_analysis/organization-checks-20261127.json](04_analysis/organization-checks-20261127.json) | File integrity, capture readability, links, and offline verification |

The saved case cpu-capture-20261113T053351Z contains 33 CPU samples. Workload-phase
average CPU was about 4.59%, measured as Linux VM average user-mode utilization.
This did not reach the historical high-CPU alert. Collection and organization
made no diagnostic model calls.

The [CPU experiment scripts](../../experiments/cpu_metric_verification/) use
experiments/result_paths.py for grouped paths. The summary points
to the relocated case. Original observations, counters, charts, and logs are
unchanged; old paths inside logs describe the original execution.
