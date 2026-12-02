# Experiments for historical diagnosis issues

This map identifies the affected runs, reproduction scripts, and checks
associated with the issues found during validation. See the saved results
for observed effects, run IDs, and implementation versions.
[Historical results index](../results/affected_tests.md)

| Finding | Experiment and entry points | Use of the experiment |
| --- | --- | --- |
| Action format and retry loop | [Five-case workflow](five_case_baseline/README.txt), [action retry retest](five_case_baseline/action_retry_retest/README.txt), [offline action replay](five_case_baseline/action_retry_retest/test_mcts_action_replay.py) | The baseline captures the old behavior. The smoke test, five-case retest, and replay target parser handling and the retry budget. |
| Missing CPU series, alert annotations, and metric interpretation | [CPU metric verification](cpu_metric_verification/), [Cases 2 and 5 evidence comparison](cpu_evidence_ablation/README.md), [Case 2 retrieval and diagnosis audits](case_2_reproduction/03_analysis/) | The verification scripts exercise the collector and native reader. The saved-report comparison holds predictions fixed. The live comparison probes alert evidence and preserves the label behavior of its run version. |
| Label extraction from tentative findings | [Label extraction retest](label_extraction_retest/README.md) and [offline scorer](evaluate_offline.py) | The old and revised prompt arms replay the same reports. The full diagnoses run Cases 2 and 5 with the revised reporter. The scorer measures agreement with references after label generation. |
| Empty-alert retrieval and unresolved expert windows | [DBPA Luna runner](dbpa_cpu_conversion/05_run_luna.py) and [trace comparison](dbpa_cpu_conversion/06_compare_luna.py) | `luna-01` records both defects. The literal window placeholders also affected the earlier Case 2, five-case, CPU evidence, and full label retest diagnostics. `luna-02` verifies both repairs. |
| Random metric dispatch and final-report metric coverage | [DBPA runner and comparison](dbpa_cpu_conversion/README.md) and [offline metric and prompt checks](offline_audit/test_offline_evaluation.py) | `luna-02` to `luna-03` joins requested metrics to the actual tool dispatches and compares values delivered to the final reporter. |
| Alert assumptions in prompts and reports | [DBPA runner and comparison](dbpa_cpu_conversion/README.md) and [offline prompt checks](offline_audit/test_offline_evaluation.py) | `luna-03` to `luna-04` compares identical empty-alert inputs. The offline tests exercise both an empty list and a recorded alert through the role assignment adapter. |
| Input provenance, anomaly detector, and Top 5 limits | [Offline audit](offline_audit/audit_cases_offline.py), [evidence-only preparation](prepare_runtime.py), and [input and scoring tests](offline_audit/test_offline_evaluation.py) | The older batches provide historical snapshots. Current tests verify evidence-only inputs and reproduce the known detector limits for interpretation. |
| Evidence support for predicted causes | [Process evaluation](process_evaluation/README.md) | Earlier manual reviews apply to the archived five-case action retest. Apply the rubric to each new report and its own tool observations. |

The [DBPA conversion steps](dbpa_cpu_conversion/README.md) establish the
input values used by the later Luna tests. The [knowledge-index build and
query scripts](knowledge_index/) track the separate embedding settings.

The standard [five-case workflow](five_case_baseline/README.txt) generated
the [current regression](../results/five_case_baseline/current-regression-01/regression-review.md).
