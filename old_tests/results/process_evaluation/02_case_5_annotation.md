# Case 5 worked manual annotation

This reviewer-calibration example was prepared by inspecting the saved
records for `testing_cases_5` in `action-retry-01`, run
`20261128T045659394835Z`. The frozen scorer recorded an exact label match.
The evidence verdicts below follow [rubric v0.1](01_root_cause_rubric.md).
Independent reviewer agreement remains to be measured.
[Run status](../five_case_baseline/action-retry-01/case-5-status.json) ·
[Saved label score](../five_case_baseline/action-retry-01/score.json)

## Completed worksheet

| Emitted root cause | Reference match | Report stance | Evidence verdict | Process credit | Confidence consistency |
| --- | --- | --- | --- | --- | --- |
| `POOR JOIN PERFORMANCE` | Yes | Tentative. A slow join query is a possible contributor and plan inefficiency is unconfirmed. | `plausible_but_unverified` | 0 | The emitted label drops the qualification. |
| `CPU CONTENTION` | Yes | Explicitly unconfirmed. The report identifies load and runnable activity and leaves CPU causation open. | `plausible_but_unverified` | 0 | The emitted label drops the qualification. |

### POOR JOIN PERFORMANCE

- **Claim and evidence used.** The report identifies a repeatedly observed
  slow query that joins five tables. The same SQL appears in the
  `workload` map with a count of 103 and in `slow_queries[0]`. This
  establishes the recorded workload count and that the query was flagged
  as slow. [Final report](../private/20261128T045659394835Z/diagnosis.md) ·
  [Case input](../private/20261128T045659394835Z/input.json)
- **Tool and source check.** The index advisor returned the heading
  `Recommended indexes:` with no entries. Citation `[5]` in the final report is
  general guidance about a poor query plan. The saved observations supply
  no execution plan or operator-level measurements for this query.
  [Diagnosis trace, lines 25–39](../private/20261128T045659394835Z/diagnosis.md) ·
  [Knowledge source](../../third_party/DB-GPT/multiagents/knowledge/domain_knowledge/query.jsonl)
- **Verdict and rationale.** A recurring slow query with several joins
  makes join cost a plausible hypothesis. The record cannot localize the
  slowness to join operators, quantify its contribution to the incident,
  or distinguish join cost from other query costs or waits. The narrative
  correctly leaves plan inefficiency open. The categorical label still
  earns **0 process credit**. A plan with actual operator timings and row
  counts, paired with query-level measurements for the incident window,
  would let a reviewer test this attribution.

### CPU CONTENTION

- **Claim and evidence used.** The `NodeLoadHigh` alert reports
  `stdload1 = 1.69`. The input contains 21 samples each for
  `node_load1` (5.68–7.14) and `node_procs_running` (1–12). These are
  load and process-activity observations. The raw load sequence begins at
  7.14 and ends at 5.68, so the report's wording about an increase has no
  verified pre-incident baseline. [Case input](../private/20261128T045659394835Z/input.json)
- **Tool and timing check.** Both experts' `cpu_usage` checks returned
  `missing_data`, `sample_count: 0`, and `is_abnormal: null`. Also,
  the input's Unix window is 07:08:58–07:09:59 UTC on 2023-10-15 and the
  alert starts at 15:09:49 UTC on the same date. The metric arrays lack
  per-sample timestamps, so alignment with the alert or workload remains
  unverified. [Diagnosis trace, lines 27 and 34](../private/20261128T045659394835Z/diagnosis.md) ·
  [Input audit](../archive/offline-audit-20261126/audit.json)
- **Verdict and rationale.** Elevated load and runnable activity make CPU
  pressure plausible. The saved case leaves CPU saturation and attribution
  to the database workload unverified. The final narrative explicitly
  acknowledges this gap, but the emitted label states a cause. That cause
  earns **0 process credit**. Time-aligned CPU measurements and evidence
  linking runnable pressure to the database workload would let a reviewer
  test the claim.

## Score calculation

| Measure | Case 5 |
| --- | --- |
| Saved exact label agreement | Pass. Two matched labels, zero extras, and zero misses. |
| Paper-style Acc | `(2 - 0.1 * 0) / 2 = 1.00`. |
| Evidence support rate (E) | `0 / 2 = 0.00`, with review coverage `2 / 2`. |
| HEval-style score under rubric v0.1 | `(0 - 0.1 * 0) / 2 = 0.00`. |
| Uncertainty | Both gaps are visible in the narrative. Neither qualification is carried into the final labels. |

The final root-cause text and label response are on lines 33 and 34 of the
[local API transcript](../private/20261128T045659394835Z/api_calls.jsonl).
The [batch analysis](../five_case_baseline/action-retry-01/analysis.txt)
includes the saved root-cause text for Case 5. The [upstream case input](../../third_party/DB-GPT/test_cases/testing_cases_5.json)
is byte-identical to the input used in this run, as recorded in the
[run status](../five_case_baseline/action-retry-01/case-5-status.json).
