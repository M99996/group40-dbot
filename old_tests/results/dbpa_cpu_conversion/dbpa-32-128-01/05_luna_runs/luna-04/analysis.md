# DBPA retest for cases without recorded alerts

Each of the same two DBPA files completed once in `luna-04`. Both staged
inputs match `luna-03` byte for byte and contain `alerts: []`. GPT-6 Luna,
the Ada index, the 0.4 retrieval distance threshold, and PostgreSQL 12.5
were held fixed. [Frozen protocol](protocol.json) ·
[Trace comparison](comparison.json) · [luna-03 analysis](../luna-03/analysis.md)

## Prompt change and offline verification

Role assignment and expert tool prompts now have a neutral recorded-alerts
heading. When the parsed alert list is empty, the role, expert, summary,
review, and report prompts use the following notice.

> No alerts were recorded for this case. Use the recorded case window and available evidence. Do not state or imply that an alert occurred.

The notice is prompt text. For inputs with recorded alerts, role assignment
and expert prompts still receive the available alert text. Offline checks
exercised the actual role assignment adapter using an empty list and an
existing recorded alert. The Docker runner passed 33 unit tests and 11
metric checks before the completed runs.
[Prompt notice](../../../../../third_party/DB-GPT/multiagents/prompt_templates/alert_context.py) ·
[Role assignment adapter](../../../../../third_party/DB-GPT/multiagents/environments/role_assigner/role_description.py#L42) ·
[Offline checks](../../../../../experiments/offline_audit/test_offline_evaluation.py)

The first Heavy Workload attempt exposed that the role adapter used its
own alert description and discarded the notice passed by the environment.
That attempt stopped before a diagnosis completed and was archived under
`results/private`. The adapter now chooses the notice from the parsed
alert list at the point where it calls the role assignment agent.

## Request verification

These counts use the user prompts recorded in the API traces.

| Request stage | Heavy Workload with notice | I/O Bottleneck with notice |
| --- | ---: | ---: |
| Role assignment | 1/1 | 1/1 |
| Expert actions | 19/19 | 24/24 |
| Expert root causes and solutions | 4/4 | 4/4 |
| Summaries and reviews | 4/4 | 4/4 |
| Final root cause and solutions | 2/2 | 2/2 |

## Final reports and labels

| DBPA reference case | `luna-03` report | `luna-04` report | Final label |
| --- | --- | --- | --- |
| Heavy Workload (`001793`) | The root-cause assessment referred to “why the alert occurred.” The recommendations included “If the alert persists.” | The assessment explicitly states that no alerts were recorded. Recommendations refer to the recorded case window. The available evidence leaves the root cause undetermined. | `None` → `None` |
| I/O Bottleneck (`004659`) | Discussed the load and process peaks and left the root cause undetermined. | Explicitly states that no alerts were recorded. Discusses the `node_load1` peak of 51.11 and the running-process peak of 74. Host capacity and a baseline are missing, so the peaks remain observations and the root cause is undetermined. | `None` → `None` |

The saved root-cause and recommendation sections in both new reports
contain no assertion that an alert occurred. The two raw label replies
were exactly `None`, which means the diagnosis assigned no confirmed
root-cause label. The I/O report discusses possible runnable work or brief
waits alongside a peak I/O wait of 1.66%. It leaves the DBPA reference
I/O bottleneck unconfirmed.
[Heavy Workload before](../luna-03/cases/dbpa-32-128-001793/diagnosis.md) ·
[Heavy Workload after](cases/dbpa-32-128-001793/diagnosis.md) ·
[I/O Bottleneck before](../luna-03/cases/dbpa-32-128-004659/diagnosis.md) ·
[I/O Bottleneck after](cases/dbpa-32-128-004659/diagnosis.md)

Both cases exposed ten measured metrics in expert requests. All six
explicit CPU requests in `luna-04` returned the expected CPU series.
Ada returned results on every query. The query counts went from 14 to 9
for Heavy Workload and from 3 to 13 for I/O Bottleneck in these replays.
[Per-case observations and labels](comparison.json)
