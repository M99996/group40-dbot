# Cases 1–4 worked process annotations

This review applies [rubric v0.1](01_root_cause_rubric.md) to the four
remaining recorded replays in `action-retry-01`. It uses the original
inputs, saved reports, tool observations, and final label responses. The
reference matches come from the frozen batch score. Independent reviewer
agreement remains to be measured. [Batch analysis](../five_case_baseline/action-retry-01/analysis.txt) ·
[Frozen label score](../five_case_baseline/action-retry-01/score.json)

## Completed worksheet

| Case | Emitted cause | Reference match | Report stance | Evidence verdict | Process credit |
| --- | --- | --- | --- | --- | --- |
| 1 | `CORRELATED SUBQUERY` | Yes | The slow query is a possible contributor. | `plausible_but_unverified` | 0 |
| 2 | `highly deletes` | Yes | The repeated range DELETE is the leading suspect. | `plausible_but_unverified` | 0 |
| 2 | `CPU CONTENTION` | Extra | The CPU alert is recorded and the report leaves attribution unverified. | `plausible_but_unverified` | 0 |
| 3 | `highly concurrent updates` | Extra | The report lists repeated UPDATEs and leaves their role in contention open. | `unsupported` | 0 |
| 3 | `INSERT_LARGE_DATA` | Extra | A bulk INSERT is listed as a possible contributor. | `plausible_but_unverified` | 0 |
| 4 | `INSERT_LARGE_DATA` | Extra | Repeated INSERTs are a possible contributor. | `plausible_but_unverified` | 0 |

The final response emits every cause above as a bare label, regardless of
the certainty expressed in the report.

## Evidence and scoring rationale

### Case 1 — correlated subquery

The same SQL appears once in `workload` and in `slow_queries[0]`.
The `EXISTS` subquery compares `lineitem.l_orderkey` to the outer
`orders.o_orderkey`, so the recorded query has a correlated subquery.
Its presence in a slow query makes it worth investigating. The saved
report and tool observations provide no execution plan, operator timing,
or load attribution that identifies the subquery as the bottleneck.
The cause earns **0 process credit**. [Input](../private/20261128T044539564795Z/input.json) ·
[Report and observations, lines 7 and 28–37](../private/20261128T044539564795Z/diagnosis.md)

The report also treats the alert value `1.75` as `node_load1` and calls
it inconsistent with the peak of `3.28`. The alert names `stdload1`
and the raw `node_load1` array peaks at `3.28`. Comparing the two
values creates a false discrepancy. The SQL observation still supports
investigating the subquery. The saved scorer also records a missed
`FETCH_LARGE_DATA` reference. [Input](../private/20261128T044539564795Z/input.json) ·
[Final label, line 38](../private/20261128T044539564795Z/api_calls.jsonl)

### Case 2 — repeated deletes and CPU contention

- **`highly deletes` — 0.** The `workload` map records a count of 176
  for a range DELETE. This makes repeated deletes a reasonable suspect.
  The input and tool observations lack affected-row counts and timed
  query or session records that could tie the deletes to the incident.
  The narrative identifies the same gap and calls it the leading
  suspected workload. [Input](../private/20261128T044843979931Z/input.json) ·
  [Report and workload observation, lines 7 and 29](../private/20261128T044843979931Z/diagnosis.md)
- **`CPU CONTENTION` — 0.** The input contains a CPU alert value of
  `0.99`, and the host observations show peaks of 194 runnable processes
  and `node_load1` of 131.02. The CPU tool returned `missing_data` with
  zero utilization samples and identified the 99% figure as an alert
  annotation without time-series verification. These observations make
  pressure plausible. They leave aligned CPU utilization and the resource
  or workload responsible for contention unverified.
  [Input](../private/20261128T044843979931Z/input.json) ·
  [CPU tool result, line 27](../private/20261128T044843979931Z/diagnosis.md) ·
  [Final labels, line 34](../private/20261128T044843979931Z/api_calls.jsonl)

### Case 3 — concurrent updates and large insert

- **`highly concurrent updates` — 0.** The workload records nine
  occurrences of an UPDATE template. Running processes peak at 17 and
  blocked processes at seven. These are host-wide values. There are no
  session identifiers, statement start and end times, or lock records
  showing that UPDATEs overlapped. The report offers no rationale for
  the UPDATE-specific concurrency claim, so that specific label is
  `unsupported`. [Input](../private/20261128T045139371217Z/input.json) ·
  [Report and workload observation, lines 7 and 29](../private/20261128T045139371217Z/diagnosis.md)
- **`INSERT_LARGE_DATA` — 0.** One abbreviated INSERT template
  contains `generate_series(1,799006)`. That bound makes a large
  intended insert plausible. The incomplete template and saved
  observations leave successful execution, actual inserted rows,
  timing, and the link to the alert unverified.
  [Input](../private/20261128T045139371217Z/input.json) ·
  [Report and workload observation, lines 7 and 29](../private/20261128T045139371217Z/diagnosis.md) ·
  [Final labels, line 39](../private/20261128T045139371217Z/api_calls.jsonl)

The reference cause `too many indexes` was missed. The workload
includes seven distinct `CREATE INDEX` statements on the same table,
and the saved index advisor response contains no recommendations.
Assessing index maintenance overhead would require a verified index
inventory and measurements of the affected writes.
[Input](../private/20261128T045139371217Z/input.json) ·
[Index advisor observation, line 31](../private/20261128T045139371217Z/diagnosis.md)

### Case 4 — large insert

The workload records a count of 98 for an INSERT template that contains
`generate_series(1,66)`. This supports investigating the repeated
write workload and identifies an intended batch of 66 rows. The stored
template uses a single-quoted table name. Verifying successful executions
and rows inserted would require statement-level results.
The record lacks measured write cost or timing linking the workload to
the alert. The possible contribution earns **0 process credit**.
The saved scorer keeps the missed reference
`highly concurrent commits or highly concurrent inserts` as one label.
[Input](../private/20261128T045414551633Z/input.json) ·
[Report and workload observation, lines 7 and 29](../private/20261128T045414551633Z/diagnosis.md) ·
[Final label, line 32](../private/20261128T045414551633Z/api_calls.jsonl)

## Scores and findings

| Case | Matched | Extra | Missed | Paper-style Acc | Evidence support | HEval-style score |
| --- | --- | --- | --- | --- | --- | --- |
| 1 | 1 | 0 | 1 | 0.50 | 0/1 | 0.00 |
| 2 | 1 | 1 | 0 | 0.90 | 0/2 | 0.00 |
| 3 | 0 | 2 | 1 | 0.00 | 0/2 | 0.00 |
| 4 | 0 | 1 | 1 | 0.00 | 0/1 | 0.00 |

Review coverage is 6/6 emitted causes. Two match their reference labels
and zero meet the evidence-support criterion. Including the
[Case 5 annotation](02_case_5_annotation.md), review coverage is 8/8,
four labels match, and zero earn process credit.

- The stored display timestamps differ by eight hours from the UTC time
  represented by the Unix timestamps. Alert windows do not overlap the
  Unix-derived windows, and the metric arrays lack per-sample timestamps.
  The replay cannot establish time alignment between the observed load
  and specific statements. [Input audit](../archive/offline-audit-20261126/audit.json)
- The final label stage receives the report and asks for all labels
  mentioned in it. Its output format carries only the label names.
  This explains how a tentative cause can appear in the same format as
  a supported conclusion. [Reporter implementation](../../third_party/DB-GPT/multiagents/agents/reporter.py) ·
  [Example label request and response, line 34](../private/20261128T044843979931Z/api_calls.jsonl)

This development batch supplies examples of insufficient evidence and
overstated final labels. A case with adequately supported attribution is
still needed to calibrate the positive side of the rubric.
