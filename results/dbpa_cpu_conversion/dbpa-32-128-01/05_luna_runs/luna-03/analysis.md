# DBPA metric routing and final-report retest

Both DBPA examples completed once with GPT-6 Luna. The staged files match
the files used in `luna-02` byte for byte, including `alerts: []`.
The Ada index, retrieval distance threshold of 0.4, and PostgreSQL 12.5
were held fixed. DBPA reference categories were kept outside the model
requests. [Frozen protocol](protocol.json) · [Trace comparison](comparison.json) ·
[luna-02 analysis](../luna-02/analysis.md)

## CPU requests and final labels

The route counts include each explicit `cpu_usage` action once. A match
requires the same name in the model action, the backend dispatch, and the
tool observation delivered to the model. All six matching observations
in `luna-03` contained the expected source samples and were classified
as `normal` by the detector.

| DBPA reference case | Correct CPU routes in `luna-02` | Correct CPU routes in `luna-03` | Measured user CPU in `luna-03` | Final label |
| --- | ---: | ---: | --- | --- |
| Heavy Workload (`001793`) | 1 of 3 | 3 of 3 | 25 samples, mean 1.8102%, peak 2.674% | `None` → `None` |
| I/O Bottleneck (`004659`) | 2 of 2 | 3 of 3 | 24 samples, mean 41.158%, peak 45.104% | `None` → `None` |

The expert requests included ten distinct measured metrics per case in
both runs. Ada returned two results on every
query. The Heavy Workload case went from 9 to 14 queries and I/O
Bottleneck went from 5 to 3. Both `luna-03` cases retrieved CPU
contention guidance and withheld a CPU contention label. `None` means
the diagnosis assigned no confirmed root-cause label. This retest used one
live run per case, so the counts describe these two observed runs.
[Per-action records, retrievals, and label replies](comparison.json)

## Upstream defect in `np.random.choice`

The original import `b397cd4` uses the expert's name to choose the
metric in `UCT_vote_function.py`, lines 547–563.

```python
if "whether_is_abnormal_metric" in parsed_response.tool:
    metric_name = self.name.lower()
    metric_name = metric_name.replace("expert","")
    metric_name = metric_name.strip()

    if "cpu" not in metric_name and "memory" not in metric_name:
        # random select metric_name as cpu or memory
        metric_name = np.random.choice(["cpu","memory"])

    metric_name = metric_name + "_" + "usage"

    parameters = {"start_time": self.start_time,
                "end_time": self.end_time,
                "metric_name": metric_name,
                "diag_id": str(self.diag_id),
                "enable_prometheus": self.enable_prometheus}
```

This branch ignores the requested metric in `parsed_response.tool_input`.
`QueryExpert` becomes `query`, which triggers the random selection.
Even identical actions could therefore inspect different series. In
the Heavy Workload `luna-02` trace, model responses 18 and 24
requested `cpu_usage`. The dispatch log shows `memory_usage` at
lines 172–173 and 236–237. Requests 19 and 25 each carried a
`memory_usage: missing_data` observation back to Luna. The final
report then incorrectly attributed missing data to CPU, even though the
configuration expert had received all 25 CPU samples. The trace
locates the first error in backend routing and the second in how the
model interpreted the returned observation.
[luna-02 Heavy Workload report](../luna-02/cases/dbpa-32-128-001793/diagnosis.md) ·
[Paired log lines](comparison.json)

The corrected dispatch reads the requested `metric_name` from the
parsed action. When the field is omitted, the fallback is
`memory_usage` for a memory expert and `cpu_usage` for other experts.
All seven explicit metric requests in the new Heavy Workload trace
kept their names, including the two memory requests. Its report now
keeps the valid CPU measurements and missing memory data distinct.
The unchanged `None` label gives both runs the same label score and
leaves the two incorrect tool calls invisible to that score.
[Corrected dispatch](../../../../../third_party/DB-GPT/multiagents/reasoning_algorithms/tree_of_thought/UCT_vote_function.py#L570) ·
[luna-03 Heavy Workload report](cases/dbpa-32-128-001793/diagnosis.md)

## I/O case report comparison

In `luna-02`, both peaks reached the experts and appeared in the
Diagnosis Process section. The final Root Cause section discussed CPU
and unverified query-plan or indexing hypotheses but omitted the load
and process peaks. In `luna-03`, the report writer received the named
tool observations directly and was instructed to discuss extreme values
and their potential impact. Both peaks are present in its input,
its refined response, and the saved Root Cause section.
[luna-02 I/O report](../luna-02/cases/dbpa-32-128-004659/diagnosis.md) ·
[Report instructions](../../../../../third_party/DB-GPT/multiagents/agents/reporter.py#L100) ·
[luna-03 I/O report](cases/dbpa-32-128-004659/diagnosis.md)

- The `node_load1` peak of **51.11** is discussed alongside the longer
  load averages. The report interprets it as a possible recent increase
  in runnable or uninterruptible work and identifies host capacity and
  baseline as limits on interpreting the load.
- The running-process peak of **74** is discussed alongside the
  blocked-process peak of **4**. The report treats it as evidence of
  activity and leaves saturation and its cause unresolved.
- I/O wait peaked at **1.66%**. The saved case lacks direct disk
  latency and throughput evidence. The report leaves the DBPA I/O
  bottleneck unconfirmed. The label request returned `None`.

The Heavy Workload report refers to an alert once in its
assessment. The staged input contains zero alerts, so that wording
has no basis in the replay. [Heavy Workload assessment](cases/dbpa-32-128-001793/diagnosis.md)
