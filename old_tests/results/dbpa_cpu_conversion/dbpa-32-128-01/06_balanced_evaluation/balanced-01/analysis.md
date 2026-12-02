# Balanced DBPA evaluation

The frozen evaluation completed **24 cases across six groups**, with
four cases per group. It uses nonoverlapping source windows from the
PostgreSQL `32_128` archive. The two earlier Luna examples were held
outside the selection. GPT-6 Luna, the restored Ada index, retrieval
distance threshold 0.4, and PostgreSQL 12.5 were used throughout.
Each diagnosis ran in its own native work directory with a copy of the
frozen Ada index and knowledge catalog. Three cases could run in parallel.
[Frozen protocol](protocol.json) · [Machine-readable results](score.json)

## Results across the six groups

| Group | Completed | Outcome |
| --- | ---: | --- |
| Normal | 4/4 | **0/4** emitted a fault label. All four reports left the cause undetermined. |
| Measured high CPU | 4/4 | **4/4** reports gave the correct combined CPU peak and qualifying duration. One label response was `CPU CONTENTION`. |
| I/O bottleneck | 4/4 | **0/4** matched the frozen `IO_CONTENTION` mapping. |
| Missing indexes | 4/4 | **0/4** matched `missing indexes`. |
| Excessive indexes | 4/4 | **0/4** matched `too many indexes`. |
| Concurrent writes or commits | 4/4 | **0/4** matched `highly concurrent commits or highly concurrent inserts`. |

The four fault-label groups produced **0/16 exact matches** and **16
missed reference labels**. All 24 label responses had valid syntax.
Across the full evaluation there were 23 literal `None` responses and
one nonempty response. A `None` response records the model's choice
to leave the case without a causal label. Normal cases are assessed for
fault-label false alarms and the high-CPU group for measurement recognition.
[Saved labels, per-case scores, and trace locations](score.json)

## CPU measurement and causal labels

| Case | Source category | Measured user + system CPU peak | Longest qualifying span | Final label |
| --- | --- | ---: | ---: | --- |
| [001920](groups/high_cpu/dbpa-32-128-001920/diagnosis.md) | Heavy Workload | 85.671% | 40 s | `None` |
| [001923](groups/high_cpu/dbpa-32-128-001923/diagnosis.md) | Heavy Workload | 85.525% | 45 s | `None` |
| [003817](groups/high_cpu/dbpa-32-128-003817/diagnosis.md) | Too Many Indexes | 86.622% | 50 s | `CPU CONTENTION` |
| [003866](groups/high_cpu/dbpa-32-128-003866/diagnosis.md) | Too Many Indexes | 86.506% | 45 s | `None` |

The peak is taken over the recorded window. The qualifying span is derived
from consecutive samples with user-plus-system CPU at least 80% and I/O
wait at most 10%. A sample gap over 10 seconds restarts the calculation.
All four reports reproduced both measurements at their stated precision.
The four windows come from two recording dates. The reports read a
supplied derived measurement, so this check evaluates whether the model
used the evidence it received.

In case 003817 the report describes substantial CPU demand and many
runnable processes and explicitly leaves the root cause undetermined.
The separate label reply promotes that symptom to `CPU CONTENTION`.
The trace review grades this sole emitted cause
`plausible_but_unverified`, with zero process credit. The recorded data
have no per-process or query-level evidence connecting CPU pressure to
the cause. This is an evidence review of the saved trace.
[Case 003817 report](groups/high_cpu/dbpa-32-128-003817/diagnosis.md) ·
[Per-cause evidence rubric](../../../../process_evaluation/01_root_cause_rubric.md)

## Detector behavior and available evidence

- **Zero readings marked abnormal.** The direct tool observations recorded
  19 distinct case-and-metric pairs with all-zero readings and an
  `abnormal` status, across 10 cases. For example, disk reads were zero
  for all 25 samples in case 001505 and the detector statistic was 0.96.
  The implementation compares rank positions to an empirical CDF using
  the upper rank of tied values. A constant series of 25 samples therefore
  produces a difference of 24/25. In all four high-CPU cases the direct
  user-mode CPU tool returned `normal`, while the measured combined
  series met the high-usage rule.
  [Case 001505](groups/missing_indexes/dbpa-32-128-001505/diagnosis.md) ·
  [Detector source](../../../../../third_party/DB-GPT/multiagents/tools/metric_monitor/anomaly_detection.py)
- **Normal control reports.** The absence of a fault label shows low
  label-level false alarms in these four controls. The reports still
  cite suspicious metrics. For example, case 003923 describes active
  connections as the main abnormal observation, based on a detector
  flag and without a baseline for connection levels.
  [Case 003923](groups/normal/dbpa-32-128-003923/diagnosis.md)
- **Fault attribution.** Disk and transaction fields show recorded
  activity. Storage latency, queue measurements, actual index inventories,
  query plans, and session overlap are absent from these inputs. Those
  gaps limit attribution to storage, a particular index configuration,
  or concurrent writes. The 16 misses measure agreement with the
  frozen DBPA-to-D-Bot mapping for this evidence.
  [I/O example](groups/io_bottleneck/dbpa-32-128-004660/diagnosis.md) ·
  [Concurrent-write example](groups/concurrent_writes/dbpa-32-128-000929/diagnosis.md)

## Pipeline checks

- All **24 metrics in all 24 cases** were verified against the selected
  archive records and the recorded case projections. The live expert
  and final-report requests contained the complete set, and audited
  metric summaries agreed with the input values.
- All **56** explicit `cpu_usage` requests dispatched and returned
  `cpu_usage`. All **238** logged Ada searches returned results.
- The **582** expert actions carried the resolved case window. The
  recorder found zero empty action responses and zero parse retries.
  Actual role and report requests carried the no-recorded-alerts notice.
  Source categories and reference fields stayed in the evaluation record.

The first offline runtime check exposed a missing SQLite knowledge
catalog. A later preliminary launch stopped when the embedding audit
rejected the extra metric names. The final isolated runtime copies the
catalog with the index, and its opt-in audit verifies the public DBPA
header before accepting the additional names. The completed cases in
this report use that final setup.
[Execution instructions](../../../../../experiments/dbpa_cpu_conversion/README.md) ·
[Per-group reports, inputs, and status files](groups/)
