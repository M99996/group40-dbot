# Alert-free retrieval and expert timing retest

`luna-02` ran the same two evidence files as `luna-01`. Both input
fingerprints match the previous run, and both inputs contain `alerts: []`.
GPT-6 Luna, the Ada index, the 0.4 retrieval threshold, and PostgreSQL 12.5
were held fixed. The reference categories remained in the evaluation
records. [Frozen protocol](protocol.json) · [Saved comparison](comparison.json)

## Runtime changes

Without a recorded alert, the knowledge action submits one request for
the recorded case window. The metric tool summarizes the available
observations and uses their names for the Ada query. It formats the
retrieved documents as general diagnostic knowledge alongside the measured
values. The solver substitutes the case bounds in its role and task
prompts. All expert action requests in the retest carry their resolved
window and retain the original relative seconds.

## What Luna received

| Case | Previous expert prompt | New expert prompt | Measured metrics | Actual retrievals with results | Final label |
| --- | --- | --- | ---: | ---: | --- |
| [Heavy Workload](cases/dbpa-32-128-001793/diagnosis.md) | Unresolved placeholders | 0–120 s, 18/18 action requests | 1 → 10 | 0 → 9/9 | `None` → `None` |
| [I/O Bottleneck](cases/dbpa-32-128-004659/diagnosis.md) | Unresolved placeholders | 0–115 s, 14/14 action requests | 1 → 10 | 0 → 5/5 | `None` → `None` |

Each baseline exposed user CPU as its sole measured metric. The retest
also delivered system CPU, idle, I/O wait, steal, the three load
averages, and running and blocked process counts. The summaries in the
saved model requests match their source windows. The I/O example exposed
a peak of 1.66% I/O wait, a peak raw `node_load1` of 51.11, and a
running-process peak of 74.

All 14 Ada queries returned two entries. Across both runs the retrieved
topics were `cpu_resource_contention`, `workload_contention`, and
`poor_query_plan`. The model received the associated guidance, including
CPU contention as a possible mechanism. Both reports withheld a final
CPU contention label.

## Diagnostic outcome

The heavy-workload final report cites the correct mean and peak user CPU
and the observed idle percentage. It also says the CPU check returned
missing data. The trace shows `cpu_usage: normal`. In requests 19 and 25,
the existing tool routing sent the query expert a `memory_usage:
missing_data` observation after it requested CPU. The final report
carried the missing-data claim over to CPU. The discrepancy concerns
interpretation and metric routing, with the CPU samples still present.

The I/O final report cites the 24 CPU samples and leaves its root cause
unresolved. The model received I/O wait, load, and process evidence, but
its final analysis does not address those measured values. The converted
window contains no disk latency, throughput, or SQL attribution, which
limits confirmation of the source's I/O bottleneck. The two runs establish
that the metric and retrieval paths work on these alert-free files. Both
reports still contain gaps in how they use the available evidence.

All 68 offline tests passed. The model-request observations, exact queries,
returned entries and distances, refined findings, and labels are in the
comparison record. [Original run](../luna-01/analysis.md) · [Trace comparison](comparison.json)
