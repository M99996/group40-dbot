# Label extraction retest for Cases 2 and 5

The pre-change workspace is recorded in local Git commit `e4263c5` with
tag `baseline-before-label-extraction-20261129`. The reporter file in that
snapshot matches the imported D-Bot version.

## How the original reporter chose labels

The environment asks the reporter to refine the root-cause analysis, choose
labels, and then refine the proposed solutions. The label step presents the
refined analysis and the same eleven allowed labels for every case. It sends
them to the model alongside the reporter's existing review messages. The
model reply is copied to the report's `labels` field. The label step contains
no keyword-matching algorithm or check of whether the report adopts a cause.
[Reporter implementation](../../../third_party/DB-GPT/multiagents/agents/reporter.py) · [Diagnosis sequence](../../../third_party/DB-GPT/multiagents/environments/dba.py#L696)

The original English prompt says “Output all the labels mentioned in the
description.” All four saved reports contained qualifications about CPU
attribution. Three historical replies still included `CPU CONTENTION`,
even though that exact label text was absent from all four report bodies.
The model could map descriptions such as high CPU load or saturation to
the allowed label without resolving whether the report endorsed the cause.
[Archived CPU evidence comparison](../../cpu_evidence_ablation/luna-ab-01/analysis.md)

## Prompt change

| Decision | Original request | Revised request |
| --- | --- | --- |
| Selection | Choose causes mentioned in the report | Include causes adopted in the final analysis as established or supported contributors |
| Uncertainty | Mentions are eligible regardless of their role in the report | Exclude symptoms, observations without a supported causal link, hypotheses, ruled-out causes, and evidence gaps |
| Scope | The analysis follows the reporter's review context | Base the selection on the final analysis and use its conclusion when explanations compete |
| Reply | A bare list or `None` | A JSON array of exact allowed labels or the same `None` sentinel |

The revised rule can still include a supported cause whose contribution is
unquantified. It applies to both language branches and changes the prompt
text in the reporter. The existing scorer accepts both historical list
strings and the revised JSON list. [Exact prompt diff](prompt_diff.md)

## Paired label replay

The replay used the same four saved Luna reports and their exact original
review context. Each report received two calls per prompt. The model,
sampling parameters, candidate labels, and report text were held fixed
within each pair. Only the last user message's instructions changed. Two
synthetic reports with explicit causal evidence ran once per prompt as
positive controls. Case reference labels were used for scoring after the
response. [Frozen protocol](protocol.json) · [Replay records](02_replays.json)

| Archived report | What its final analysis supports | Original prompt, two calls | Revised prompt, two calls |
| --- | --- | --- | --- |
| Case 2 A | The 99% CPU alert is unverified by telemetry. Repeated DELETE executions are a candidate cause. | `highly deletes` and `CPU CONTENTION` both times | `None` both times |
| Case 2 B | System pressure and repeated DELETE executions were observed. Their causal relationship and the CPU source are inconclusive. | `highly deletes` and `CPU CONTENTION` both times | `None` both times |
| Case 5 A | Elevated load and a slow multi-table query were observed. The join bottleneck and CPU saturation are unconfirmed. | `POOR JOIN PERFORMANCE` and `CPU CONTENTION` both times | `None` both times |
| Case 5 B | The same query is a possible contributor and the report leaves CPU saturation and definitive cause open. | `POOR JOIN PERFORMANCE` once alone and once with `CPU CONTENTION` | `None` both times |

Across the eight archived-report replies per prompt, CPU labels fell from
7 to 0. Agreement with the annotated conclusions of the four reports rose
from 0/8 to 8/8. Exact agreement with the dataset's reference labels fell
from 3/8 to 0/8. Each positive control produced its intended label under
both prompts. The replay used 20 live label calls in total, including the
four control calls. The eight replies per version represent two repetitions
of four reports.

Here, `None` means the report leaves every allowed cause below the new
selection criterion. The original diagnoses still describe anomalies and
workload observations. These replays test how well the labels reflect the
report. Verifying whether the report itself interpreted the telemetry and
established causality remains a separate evaluation. [Per-root-cause rubric](../../process_evaluation/01_root_cause_rubric.md)

## Full diagnosis checks

Each original case completed once through the standard D-Bot entry point
with the revised reporter, GPT-6 Luna, Ada, the 0.4 retrieval threshold,
and PostgreSQL 12.5. The evidence-only input hashes matched the corresponding
unmasked arms of the earlier CPU experiment. The saved calls confirm that
each final label request used its own refined report and the exact revised
prompt. [Full run records](03_full_diagnoses.json)

| Case | Earlier labels on the same input | Revised full-run labels | Revised actions | Revised retrievals with hits | Parse retries |
| --- | --- | --- | ---: | ---: | ---: |
| 2 | `highly deletes`, `CPU CONTENTION` | `None` | 15 | 8/8 | 0 |
| 5 | `POOR JOIN PERFORMANCE`, `CPU CONTENTION` | `None` | 17 | 15/15 | 0 |

Case 2's CPU tool returned zero samples and identified 99% as an
unverified alert reading. The report observed workload pressure and 176
DELETE executions, with no query plan, rows affected, or timings to
establish a link between the DELETE and the CPU alert.

Case 5's CPU tool returned zero samples and no CPU utilization observation.
The report observed a slow multi-table query with 103 executions and left
its contribution to the load alert and its execution-plan efficiency
undetermined. It still used the normalized alert value 1.69 as
`node_load1`. The actual alert was `stdload1`, and the tool observation
gave a separate raw `node_load1` peak of 7.14. The distinction is visible
in the fresh API trace before the reporter's label call.

Exact reference-label agreement across the two earlier unmasked runs was
1/2. Across the two new full runs it was 0/2. The full runs regenerate
expert analysis, so their label changes reflect a fresh diagnostic
trajectory as well as the revised instructions. The paired replays isolate
the prompt effect. The 63 existing offline regression tests passed in the
pinned runner.
