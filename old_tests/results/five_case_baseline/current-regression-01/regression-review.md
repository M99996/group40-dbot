# Current five-case regression

All five bundled cases completed once under protocol `dbot-five-case-dev-v2`.
The diagnosis ran with GPT-6 Luna, the restored Ada index, a 0.4 retrieval
distance threshold, and PostgreSQL 12.5. The staged evidence bytes match the
protocol. The runtime retains each case's recorded alert, workload, and
metric evidence. [Frozen protocol](protocol.json) · [Run state](batch.json)

## Label scores

| Batch | Completed | Exact label sets | Micro F1 | Matched / extra / missed labels |
| --- | ---: | ---: | ---: | ---: |
| [baseline-01](../baseline-01/score.json) | 5/5 | 1/5 | 0.222 | 1 / 1 / 6 |
| [action-retry-01](../action-retry-01/score.json) | 5/5 | 1/5 | 0.533 | 4 / 4 / 3 |
| [current-regression-01](score.json) | 5/5 | 0/5 | 0.000 | 0 / 0 / 7 |

The raw label request returned exactly `None` in each case. This is a valid
empty prediction. It records the model's abstention from assigning any
confirmed cause. The scorer counted all seven reference labels as missed.
The batches share the cases and label-agreement rules. The current batch
includes cumulative changes to input preparation, tool routing, and
reporting, so these results measure the combined regression.
[Saved predictions](predictions.json) · [Generated English analysis](analysis.txt)

## Trace checks

- All **67** expert action prompts contained their resolved case windows.
  The logs show zero empty action replies and zero parse retries.
- All **12** explicit CPU metric checks dispatched `cpu_usage` and
  returned that metric. Each returned `missing_data` with zero samples,
  consistent with the bundled inputs.
- All **41** logged knowledge lookups executed. **38** returned at least
  one result. The three empty lookups were in Case 4. These counts describe
  actual searches at the fixed threshold.
- All five role assignment requests received a description of the
  recorded alert. The staged inputs excluded evaluation-only fields.
  A literal scan of saved request messages found no matches for the
  withheld description or command strings checked.

The case statuses identify the local raw trace directories.
[Case 1](case-1-status.json) · [Case 2](case-2-status.json) ·
[Case 3](case-3-status.json) · [Case 4](case-4-status.json) ·
[Case 5](case-5-status.json) · [Analysis statistics](analysis-summary.json)

## Evidence in the final reports

This trace review uses the [per-root-cause rubric](../../process_evaluation/01_root_cause_rubric.md).
With no emitted labels, there are no cause rows to grade and the evidence
support rate is unavailable. The reports still contain hypotheses and
claims whose support can be checked.

| Case | What the report or trace establishes | Evidence gap or reporting issue |
| --- | --- | --- |
| 1 | The raw load peak is 3.28. The report says CPU data is missing and discusses the recorded slow query with an `EXISTS` clause. | The report leaves that query a candidate. No execution plan or operator timings link the correlated subquery to the slowdown. [Report](../../private/20261130T074136861374Z/diagnosis.md) |
| 2 | The report separates the 99% alert annotation from the absent CPU series and records a count of 176 range DELETEs. | The claim that the DELETE workload was “temporally associated” is unsupported. The stored observations do not align query execution times to the metric peaks, and the stored alert window does not overlap the Unix window. [Report](../../private/20261130T074458706245Z/diagnosis.md) · [Input audit](../../archive/offline-audit-20261126/audit.json) |
| 3 | Seven `CREATE INDEX` statements reached expert and summary requests. The reviews mention index creation generically. | The specific statements were absent from the final report request, and the final analysis omits index creation altogether. Index counts in the workload do not establish the live index inventory or the cost of index maintenance. [API trace, requests 30–34](../../private/20261130T074801602186Z/api_calls.jsonl) · [Report](../../private/20261130T074801602186Z/diagnosis.md) |
| 4 | The workload map records a count of 98 for the INSERT template, which contains `generate_series(1,66)`. | The reported 66 rows describe the template's intended output. The evidence lacks actual per-execution row counts, commit records, and session overlap needed to confirm a concurrent write cause. [Input](../../private/20261130T075057093304Z/input.json) · [Report](../../private/20261130T075057093304Z/diagnosis.md) |
| 5 | The report uses the raw load peak of 7.14 and the running-process peak of 12, and discusses the slow multi-table query. | The case lacks a CPU series and a measured query plan. Both join cost and CPU attribution remain unconfirmed. The earlier full label-set match in this case had no evidence-supported cause under the worked review. [Report](../../private/20261130T075339064582Z/diagnosis.md) · [Earlier Case 5 annotation](../../process_evaluation/02_case_5_annotation.md) |

The observed execution checks passed. All seven reference causes remain
unmatched, and the report review found a timing claim in Case 2 and a
workload evidence omission in Case 3.
[Historical issue index](../../affected_tests.md)
