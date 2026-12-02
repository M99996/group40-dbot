# Historical tests affected by diagnosis issues

Use this index when selecting results for comparison. The links point to the
original batches and their supporting evidence. An issue listed as confirmed
was visible in the saved trace or report. A batch that used earlier code is
also marked for review when the effect on individual calls is unknown.
[Matching experiment index](../experiments/affected_tests.md)

## Confirmed effects

| Finding | Affected results | Evidence from the archived tests |
| --- | --- | --- |
| Empty action responses, malformed actions, and repeated parse retries | [Five-case baseline](five_case_baseline/baseline-01/analysis.txt), especially Cases 2–4, and [early Case 2 traces](case_2_reproduction/README.md) | The early MPNet and upstream-restored runs logged 3 and 5 retries. In the later baseline, repeats consumed many attempts. The [Case 4 smoke test](five_case_baseline/action-retry-01/02_smoke/analysis.txt) and [five-case action retest](five_case_baseline/action-retry-01/04_comparison/analysis.txt) verified the parser repair. Both retests predate later diagnosis changes. |
| Missing CPU evidence and confusion between normalized load and raw load | [Three Case 2 diagnoses](case_2_reproduction/README.md), [five-case baseline](five_case_baseline/baseline-01/analysis.txt) Case 5, [action retest Case 1 annotation](process_evaluation/03_cases_1_to_4_annotations.md), and [live CPU evidence comparison](cpu_evidence_ablation/luna-ab-01/analysis.md) Cases 2 and 5 | The original case files lack usable CPU utilization series. The Case 2 alert reading is available as alert evidence. In Cases 1 and 5, old reports conflated normalized alert load with raw `node_load1` or overlooked process evidence. [CPU collector verification](cpu_metric_verification/03_verify/metric-repair-summary.json) checks the repair with a separate recording. The [offline CPU evidence comparison](cpu_evidence_ablation/cpu-evidence-01/analysis.md) keeps earlier reports fixed and documents the evidence gaps. |
| Label extraction lost the report's qualifications | [Case 2 Ada and restored diagnoses](case_2_reproduction/03_analysis/cpu-contention-trace.json), [both historical five-case batches](five_case_baseline/action-retry-01/04_comparison/analysis.txt), and [CPU evidence comparison](cpu_evidence_ablation/luna-ab-01/analysis.md) | The old label prompt accepted causes mentioned in the analysis. In several traced cases, the report left CPU contention unconfirmed and the final response still included that label. The old-prompt arm of [label-prompt-01](label_extraction_retest/label-prompt-01/analysis.md) reproduces that behavior. Its revised-prompt arm and full Cases 2 and 5 diagnose on the newer label rule while retaining the other limitations of that date. |
| Empty alerts prevented knowledge retrieval | [DBPA luna-01](dbpa_cpu_conversion/dbpa-32-128-01/05_luna_runs/luna-01/analysis.md), both cases | The knowledge tool dispatched six actions per case with empty parameters and made zero index queries. [luna-02](dbpa_cpu_conversion/dbpa-32-128-01/05_luna_runs/luna-02/analysis.md) verified the fallback path with identical inputs. |
| Expert prompts retained literal window placeholders | All 22 diagnoses in the three Case 2 runs, `baseline-01`, `action-retry-01` and its smoke test, `luna-ab-01`, the two full `label-prompt-01` runs, and DBPA `luna-01` | All 508 archived expert action prompts in these runs retained `${start_time}` or `${end_time}`. [luna-02](dbpa_cpu_conversion/dbpa-32-128-01/05_luna_runs/luna-02/analysis.md) verified the interpolation repair. |
| Random metric dispatch overrode the requested metric | 17 diagnoses across both five-case batches, the Case 4 smoke test, the CPU evidence comparison, the full label-prompt retest, and early DBPA tests | The archive pairs 22 explicit `cpu_usage` requests with `memory_usage` observations. The table below marks each affected case or arm. [luna-03](dbpa_cpu_conversion/dbpa-32-128-01/05_luna_runs/luna-03/analysis.md#upstream-defect-in-nprandomchoice) preserves the original `np.random.choice` code, two matched dispatch lines, and the corrected comparison. |
| Tool evidence was lost during report writing | [DBPA luna-02](dbpa_cpu_conversion/dbpa-32-128-01/05_luna_runs/luna-02/analysis.md), I/O case | The experts received load peak 51.11 and running-process peak 74. Both were absent from the final root-cause analysis. [luna-03](dbpa_cpu_conversion/dbpa-32-128-01/05_luna_runs/luna-03/analysis.md) verified direct evidence delivery to the report prompt and discussion of both peaks. |
| Prompt text assumed an alert existed | [DBPA luna-02](dbpa_cpu_conversion/dbpa-32-128-01/05_luna_runs/luna-02/analysis.md) and [luna-03](dbpa_cpu_conversion/dbpa-32-128-01/05_luna_runs/luna-03/analysis.md), Heavy Workload | Both inputs had `alerts: []`. The `luna-02` recommendations referred to an alert window. In `luna-03`, the assumption passed through the experts into the assessment and recommendations. [luna-04](dbpa_cpu_conversion/dbpa-32-128-01/05_luna_runs/luna-04/analysis.md) verifies the empty-alert notice and the final reports for both cases. Its first, aborted role-assignment attempt is documented separately. |

## Confirmed CPU requests that returned memory

Counted only where the next saved request contains the same assistant
action immediately followed by a named tool observation. A case absent
from the table can still contain unpaired calls from the earlier code.

| Batch | Affected cases or arms and number of mismatches |
| --- | --- |
| [baseline-01](five_case_baseline/baseline-01/batch.json) | Case 1 (1), Case 2 (2), Case 4 (1), Case 5 (1) |
| [action-retry-01](five_case_baseline/action-retry-01/batch.json) | Cases 1–4 (1 each), plus the separate [Case 4 smoke test](five_case_baseline/action-retry-01/02_smoke/case-4-status.json) (1) |
| [luna-ab-01](cpu_evidence_ablation/luna-ab-01/comparison.json) | Case 2 A (1), Case 2 B (1), Case 5 B (2) |
| [label-prompt-01 full diagnoses](label_extraction_retest/label-prompt-01/03_full_diagnoses.json) | Case 2 (2), Case 5 (1) |
| [DBPA luna-01](dbpa_cpu_conversion/dbpa-32-128-01/05_luna_runs/luna-01/comparison.json) | Heavy Workload (1), I/O Bottleneck (2) |
| [DBPA luna-02](dbpa_cpu_conversion/dbpa-32-128-01/05_luna_runs/luna-02/comparison.json) | Heavy Workload (2) |

## Related controls and limitations

- **Evidence-only inputs.** The [historical Case 2 runs](case_2_reproduction/README.md)
  used different input preparation and retrieval settings. The older full
  five-case results [baseline-01](five_case_baseline/baseline-01/protocol.json)
  and [action-retry-01](five_case_baseline/action-retry-01/protocol.json)
  predate the current evidence-only input contract. Treat these records
  as historical comparisons. Archived requests reviewed for the reference
  descriptions yielded no confirmed leak.
- **Metric detector and Top 5 selection.** The [offline data and detector audit](archive/offline-audit-20261126/audit.json)
  reproduces upstream limitations in controlled checks. These remain
  limitations of diagnoses that rely on those functions. The archive
  establishes the defects without attributing a specific label error to
  either function automatically.
- **Source timing and missing CPU data.** The same [input audit](archive/offline-audit-20261126/audit.json)
  records an eight-hour difference when display fields are read as UTC,
  nonoverlap between the recorded alert and Unix windows, and absent CPU
  utilization in all five bundled cases. The prompt interpolation repair
  renders the supplied window. Temporal attribution still requires
  aligned evidence.
- **Archived process reviews.** The [Case 5 review](process_evaluation/02_case_5_annotation.md)
  and [Cases 1–4 reviews](process_evaluation/03_cases_1_to_4_annotations.md)
  annotate `action-retry-01`. Their evidence verdicts refer to those
  saved reports and labels.
- **Embedding configuration.** The [fixed-query comparison](case_2_reproduction/03_analysis/latest-retrieval-model-comparison.json)
  and [knowledge-index records](knowledge_index/README.md) document the
  MPNet and Ada configurations. The early MPNet zero-hit results describe
  that retrieval setup. The empty-alert dispatch defect above concerns
  a separate code path.
- **Dataset and measurement checks.** [DBPA conversion verification](dbpa_cpu_conversion/dbpa-32-128-01/04_verification/verification.json)
  checks source and converted measurements. The [CPU capture](cpu_metric_verification/README.md)
  is a separate measured workload. Use both for metric verification.

## Current five-case regression

[current-regression-01](five_case_baseline/current-regression-01/regression-review.md)
records all five bundled cases on the current implementation, with the
new trace checks, label scores, and report evidence review.
