# Experiment Scripts

The [results guide](../results/README.md) points to the saved results for each workflow. The [issue index](affected_tests.md) connects individual code problems to the scripts that verify them.

## Shared Entry Points

| File or folder | Purpose |
| --- | --- |
| [compose.yaml](compose.yaml) · [environment checks](environment_checks/) | Prepare and check the Docker runner, PostgreSQL, dependencies, and model access |
| [run_case.py](run_case.py) · [standalone support](standalone_runs/) | Run one diagnosis and save its status and local traces |
| [prepare_runtime.py](prepare_runtime.py) · [result_paths.py](result_paths.py) | Prepare inputs and define the paths used by shared workflows |
| [evaluate_offline.py](evaluate_offline.py) · [evaluation protocol](evaluation_protocol.json) | Score predicted labels against the reference labels |

## Workflows and Saved Outputs

| Scripts and configuration | Saved outputs |
| --- | --- |
| [Final evaluation](final_evaluation/) | [Final evaluation guide](../results/final_evaluation/final-02/README.md) links SQL capture, frozen inputs, diagnosis runs, and evidence review |
| [DBPA conversion and evaluation](dbpa_cpu_conversion/README.md) | [Source data, converted inputs, and verification](../results/dbpa_cpu_conversion/README.md). `05_run_luna.py` and `06_compare_luna.py` generate and compare runs in `05_luna_runs/`. `07_balanced_evaluation.py` uses `06_balanced_evaluation/`. |
| [Five-case workflow](five_case_baseline/README.txt) | [Five-case batches](../results/five_case_baseline/), including the current regression and the earlier baseline |
| [SQL index evidence capture](sql_index_evidence/) | [Read-only retest](../results/sql_index_evidence/readonly-01/analysis.md) and [controlled index diagnoses](../results/sql_index_evidence/controlled-luna-01/analysis.md) |
| [Process evaluation](process_evaluation/README.md) | [Evidence rubric and human annotations](../results/process_evaluation/) |
| [Knowledge index](knowledge_index/) | [Earlier Ada and restored upstream builds](../results/knowledge_index/README.md) |
| [CPU metric verification](cpu_metric_verification/) | [CPU preparation, capture, verification, and analysis](../results/cpu_metric_verification/README.md), with matching step names |
| [Case 2 analysis](case_2_reproduction/03_analysis/) | [Case 2 reports and retrieval comparisons](../results/case_2_reproduction/README.md) generated with the shared diagnostic runner |
| [Action retry retest](five_case_baseline/action_retry_retest/README.txt) | [Case 4 smoke check and five-case comparison](../results/five_case_baseline/action-retry-01/04_comparison/analysis.txt) |
| [CPU evidence comparison](cpu_evidence_ablation/README.md) | [Recorded and live comparisons for Cases 2 and 5](../results/cpu_evidence_ablation/README.md) |
| [Label extraction retest](label_extraction_retest/README.md) | [Prompt replays and full diagnoses for Cases 2 and 5](../results/label_extraction_retest/README.md) |
| [Offline audit](offline_audit/) | [November 26 audit and verification](../results/archive/offline-audit-20261126/) |

The [archive guide](../results/archive/README.md) lists earlier batches and explains which saved paths are still read by comparison scripts. The audit script accepts `--output` to select a path for a new result. Standalone environment and diagnosis status folders appear under `results/` when those commands run. See the [project README](../README.md) for the setup and single-run commands.
