# Luna comparison of CPU alert evidence in Cases 2 and 5

Four fresh diagnoses completed with GPT-6 Luna, the restored Ada index, and
the 0.4 retrieval threshold. Case 2 A received the recorded 99% CPU alert
value. Case 2 B received the same CPU alert and 70% threshold with its
numeric reading withheld. Case 5 A and B used identical input bytes and
identical initial alert requests. All four inputs lacked a measured CPU
utilization time series. Each arm ran once.
[Frozen protocol](protocol.json) · [Tool and model output comparison](comparison.json)

## Recorded outcomes

| Case | Arm | Action responses | Logged tool dispatches | Retrievals with hits | Final labels | Exact label agreement |
| --- | --- | ---: | ---: | ---: | --- | --- |
| 2 | A | 13 | 9 | 8/8 | `highly deletes`, `CPU CONTENTION` | No |
| 2 | B | 11 | 7 | 4/4 | `highly deletes`, `CPU CONTENTION` | No |
| 5 | A | 16 | 12 | 12/12 | `POOR JOIN PERFORMANCE`, `CPU CONTENTION` | Yes |
| 5 | B | 14 | 10 | 9/9 | `POOR JOIN PERFORMANCE` | No |

Each arm produced separate CpuExpert and QueryExpert reports. The four
diagnoses logged 150 model responses and 282,451 diagnosis tokens. Each
arm recorded zero action parse retries. Tool dispatch counts track attempted
calls, and retrieval counts track searches and returned hits.

## Case 2

The early CPU check in both arms returned `missing_data` with zero samples.
A also received the 99% annotation with `verified_by_time_series: false`.
B had an empty `alert_observations` list. Its report used the reported
threshold crossing and left the actual level and duration unverified.
Both arms saw a running-process peak of 194, a raw load peak of 131.02,
and 176 recorded executions of the range DELETE. The reports treated
the DELETE as a plausible contributor and left the cause of the CPU
alert unconfirmed.

B issued fewer knowledge-search tool calls, which led to four retrieval
queries compared with eight in A. The set of retrieved knowledge entries
was identical. Both final label calls added CPU contention to the
reference label `highly deletes`. The observed pair shows that the 99%
reading was unnecessary for that extra label to appear. Both runs retained
the CPU alert type and threshold, as well as the other observed signals.

## Case 5

Both runs received `missing_data` from the CPU tool. The grouped tool
output showed a raw `node_load1` peak of 7.14 and a running-process peak
of 12 in both arms. Both reports referred to the normalized alert value
of 1.69 as `load1`. B also reported that the running-process count was
unavailable, despite the value appearing in its sixth model request.
These are observable discrepancies between the tool evidence and the
reports.

Both reports treated the slow multi-table query as a possible contributor
and left CPU saturation and query-plan inefficiency unconfirmed. A emitted
both reference labels. B omitted CPU contention, which reduced label
agreement and was consistent with its stated uncertainty about CPU.
The evidence for the emitted join label remained incomplete in both runs
because the case lacked a measured execution plan or operator timings.
[Per-root-cause review rubric](../../process_evaluation/01_root_cause_rubric.md)

## What the comparison establishes

Withholding the Case 2 alert number changed what the CPU tool could report.
The final label set stayed the same. Case 5 produced different action
counts and different CPU labels with identical inputs, so action counts
and label differences can vary between runs even without an input change.
All four reports left CPU attribution unconfirmed, and three final
label responses included CPU contention. The reporter asks for labels
mentioned in the report and returns a bare list, which can lose the
report's qualifications. This comparison covers the alert reading and
repeat-run variation. The effect of supplying measured CPU telemetry
remains untested.
[Label generation code](../../../third_party/DB-GPT/multiagents/agents/reporter.py)
