# DBPA role-assignment retest

Both conditions completed all **24 cases across six groups**. Each retest used the exact input bytes seen by the original diagnosis, including an empty alerts array. The two runs used GPT-6 Luna with reasoning effort `none`, the same Ada index and knowledge catalog, the 0.4 retrieval distance threshold, PostgreSQL 12.5, and three parallel case slots. The revised router read numerical summaries before selecting specialists, preserved the model's ranking, and allowed up to three experts to proceed. This is one paired replay of the three changes together.
[Baseline analysis](../balanced-01/analysis.md) · [Retest protocol](protocol.json) · [Retest scores](score.json)

## Routing and final labels by group

The arrow runs from `balanced-01` to `role-routing-01`. Specialist counts are case counts out of four within each row. A specialist counted only when the console listed it as assigned and the API trace contained its expert root-cause response.

| Group | CpuExpert assigned | IndexExpert assigned | Literal `None` | Exact label-set matches |
| --- | ---: | ---: | ---: | ---: |
| Normal control | 0 → 0 | 0 → 0 | 4 → 4 | — |
| Measured high CPU | 0 → 4 | 0 → 0 | 3 → 2 | — |
| I/O bottleneck | 0 → 4 | 0 → 0 | 4 → 4 | 0/4 → 0/4 |
| Missing indexes | 0 → 0 | 0 → 0 | 4 → 4 | 0/4 → 0/4 |
| Excessive indexes | 0 → 1 | 0 → 0 | 4 → 4 | 0/4 → 0/4 |
| Concurrent writes or commits | 0 → 0 | 0 → 0 | 4 → 4 | 0/4 → 0/4 |

**`None` responses changed from 23/24 to 22/24.** 23/24 raw label replies were identical. The only changed case was 003866. All final label responses had valid syntax in both conditions. Exact label-set agreement on the 16 fault-label cases was 0/16 → 0/16. Normal-control fault labels were 0/4 → 0/4. The high-CPU cohort is evaluated for recognition of measured CPU pressure under the frozen rule.

## Diagnostic process

All 24 retest role requests included the 24 verified metric summaries for their respective cases. Every assigned expert produced an expert root-cause response. The trace confirms that the model's ranking reached the diagnosis entry point in each retest. Expert-side and final-report requests also contained all 24 planned metrics per case in both conditions.

| Trace check | Baseline → retest |
| --- | ---: |
| Distinct role-assignment requests | 1 → 24 |
| Expert root-cause analyses | 48 → 72 |
| Cases with three participating experts | 0 → 24 |
| Logged Luna diagnosis calls | 1,113 → 1,532 |
| Logged Luna tokens | 4,895,590 → 6,706,978 |
| Expert action requests | 582 → 807 |
| Empty expert action responses | 0 → 0 |
| Logged action parse retries | 0 → 0 |
| Ada searches with at least one hit | 238/238 → 333/333 |
| Explicit CPU checks with CPU dispatch and observation | 56/56 → 102/102 |
| Distinct case–metric pairs flagged abnormal with all-zero samples | 19 → 16 |

### CPU specialist coverage

`CpuExpert` participated in 0/4 → 4/4 of the high-CPU cases. Luna put the CPU specialist first in 4/4 retest cases. The final report in each of the four high-CPU cases reproduced the recorded combined CPU peak and qualifying duration in both conditions, at the report's stated precision. The qualifying span uses user-plus-system CPU of at least 80%, I/O wait at most 10%, and a maximum sample gap of 10 seconds.

| High-CPU window | DBPA source category | Combined CPU peak | Longest qualifying span | Retest rank |
| --- | --- | ---: | ---: | --- |
| [001920](groups/high_cpu/dbpa-32-128-001920/diagnosis.md) | Heavy Workload | 85.671% | 40 s | 1st |
| [001923](groups/high_cpu/dbpa-32-128-001923/diagnosis.md) | Heavy Workload | 85.525% | 45 s | 1st |
| [003817](groups/high_cpu/dbpa-32-128-003817/diagnosis.md) | Too Many Indexes | 86.622% | 50 s | 1st |
| [003866](groups/high_cpu/dbpa-32-128-003866/diagnosis.md) | Too Many Indexes | 86.506% | 45 s | 1st |

In **003817**, the new CPU expert linked the sustained load and runnable processes to possible CPU contention. The final report recorded **86.622%** combined CPU and a **50-second** high-usage span, while leaving the responsible workload undetermined. The separate label stage emitted `CPU CONTENTION` in both runs. Under the project's evidence rubric this is a plausible, unverified cause. The recorded window supports pressure and lacks CPU-capacity and per-process or query-level attribution.
[Baseline report](../balanced-01/groups/high_cpu/dbpa-32-128-003817/diagnosis.md) · [Retest report](groups/high_cpu/dbpa-32-128-003817/diagnosis.md) · [Retest trace](../../../../private/20261130T175327680114Z/api_calls.jsonl) · [Evidence rubric](../../../../process_evaluation/01_root_cause_rubric.md)

In **003866**, the final reply changed from `None` to `CPU CONTENTION`. The CPU expert identified elevated CPU demand and left the responsible process or SQL undetermined. The ChiefDBA report opened by saying that no specific root cause was confirmed, recorded **86.51%** combined CPU and a **45-second** qualifying span, and noted that core capacity and attribution were unavailable. In the saved API trace, the CPU expert's analysis is on line 14, the report refinement on line 57, and the new causal label on line 58. The label stage promoted a supported pressure observation into an unverified causal label.
[Baseline report](../balanced-01/groups/high_cpu/dbpa-32-128-003866/diagnosis.md) · [Retest report](groups/high_cpu/dbpa-32-128-003866/diagnosis.md) · [Retest trace](../../../../private/20261130T180239277392Z/api_calls.jsonl)

In **001920**, the new CPU expert's draft included an erroneous `0%–130%` CPU range. The input's user-mode CPU samples ran from 36.142% to 82.543%. The value 130 was the maximum recorded active connection count. The final report used the correct rounded CPU range and the correct combined CPU peak. This case illustrates why the final evidence audit still checks each draft against the recorded measurements.
[Retest trace](../../../../private/20261130T173524770602Z/api_calls.jsonl) · [Retest report](groups/high_cpu/dbpa-32-128-001920/diagnosis.md)

### Index and query evidence

Across the eight index-targeted windows, `IndexExpert` participated in 0/8 → 0/8, while `QueryExpert` participated in 0/8 → 2/8. The index advisor's return reached diagnosis in 5/8 → 4/8 of those windows. Recommendations with any entries appeared in 0/8 → 0/8 windows. The advisor builds candidates from recorded workload query templates. These inputs provide aggregate activity counters and an empty workload. Index inventory, execution plans, and SQL are absent.
[Index advisor source](../../../../../third_party/DB-GPT/multiagents/tools/index_advisor/api.py)

In **003155**, the added query expert reviewed an empty index-advisor result and left an index-related cause unconfirmed. In concurrent-write case **000929**, `QueryExpert` was nominated and dropped before expert diagnosis in the baseline. In the retest it completed an analysis and treated query-plan inefficiency as a hypothesis with no recorded slow SQL or execution plan. Both cases emitted `None` in both conditions.
[003155 retest report](groups/too_many_indexes/dbpa-32-128-003155/diagnosis.md) · [000929 baseline report](../balanced-01/groups/concurrent_writes/dbpa-32-128-000929/diagnosis.md) · [000929 retest report](groups/concurrent_writes/dbpa-32-128-000929/diagnosis.md)

## Paired case outcomes

| Group | Case reports | Baseline experts | Retest experts in priority order | Baseline label | Retest label |
| --- | --- | --- | --- | --- | --- |
| Normal control | [003923](groups/normal/dbpa-32-128-003923/diagnosis.md) ([baseline](../balanced-01/groups/normal/dbpa-32-128-003923/diagnosis.md)) | `DiskExpert`, `IoExpert` | `IoExpert`, `WorkloadExpert`, `DiskExpert` | `None` | `None` |
| Normal control | [004167](groups/normal/dbpa-32-128-004167/diagnosis.md) ([baseline](../balanced-01/groups/normal/dbpa-32-128-004167/diagnosis.md)) | `DiskExpert`, `IoExpert` | `WorkloadExpert`, `IoExpert`, `QueryExpert` | `None` | `None` |
| Normal control | [004407](groups/normal/dbpa-32-128-004407/diagnosis.md) ([baseline](../balanced-01/groups/normal/dbpa-32-128-004407/diagnosis.md)) | `DiskExpert`, `IoExpert` | `IoExpert`, `DiskExpert`, `WorkloadExpert` | `None` | `None` |
| Normal control | [004642](groups/normal/dbpa-32-128-004642/diagnosis.md) ([baseline](../balanced-01/groups/normal/dbpa-32-128-004642/diagnosis.md)) | `DiskExpert`, `IoExpert` | `IoExpert`, `DiskExpert`, `WorkloadExpert` | `None` | `None` |
| Measured high CPU | [001920](groups/high_cpu/dbpa-32-128-001920/diagnosis.md) ([baseline](../balanced-01/groups/high_cpu/dbpa-32-128-001920/diagnosis.md)) | `DiskExpert`, `IoExpert` | `CpuExpert`, `WorkloadExpert`, `QueryExpert` | `None` | `None` |
| Measured high CPU | [001923](groups/high_cpu/dbpa-32-128-001923/diagnosis.md) ([baseline](../balanced-01/groups/high_cpu/dbpa-32-128-001923/diagnosis.md)) | `DiskExpert`, `IoExpert` | `CpuExpert`, `WorkloadExpert`, `QueryExpert` | `None` | `None` |
| Measured high CPU | [003817](groups/high_cpu/dbpa-32-128-003817/diagnosis.md) ([baseline](../balanced-01/groups/high_cpu/dbpa-32-128-003817/diagnosis.md)) | `DiskExpert`, `IoExpert` | `CpuExpert`, `WorkloadExpert`, `QueryExpert` | `["CPU CONTENTION"]` | `["CPU CONTENTION"]` |
| Measured high CPU | [003866](groups/high_cpu/dbpa-32-128-003866/diagnosis.md) ([baseline](../balanced-01/groups/high_cpu/dbpa-32-128-003866/diagnosis.md)) | `DiskExpert`, `IoExpert` | `CpuExpert`, `WorkloadExpert`, `QueryExpert` | `None` | `["CPU CONTENTION"]` |
| I/O bottleneck | [004660](groups/io_bottleneck/dbpa-32-128-004660/diagnosis.md) ([baseline](../balanced-01/groups/io_bottleneck/dbpa-32-128-004660/diagnosis.md)) | `DiskExpert`, `IoExpert` | `WorkloadExpert`, `IoExpert`, `CpuExpert` | `None` | `None` |
| I/O bottleneck | [004679](groups/io_bottleneck/dbpa-32-128-004679/diagnosis.md) ([baseline](../balanced-01/groups/io_bottleneck/dbpa-32-128-004679/diagnosis.md)) | `IoExpert`, `WorkloadExpert` | `WorkloadExpert`, `QueryExpert`, `CpuExpert` | `None` | `None` |
| I/O bottleneck | [004699](groups/io_bottleneck/dbpa-32-128-004699/diagnosis.md) ([baseline](../balanced-01/groups/io_bottleneck/dbpa-32-128-004699/diagnosis.md)) | `DiskExpert`, `IoExpert` | `WorkloadExpert`, `IoExpert`, `CpuExpert` | `None` | `None` |
| I/O bottleneck | [004718](groups/io_bottleneck/dbpa-32-128-004718/diagnosis.md) ([baseline](../balanced-01/groups/io_bottleneck/dbpa-32-128-004718/diagnosis.md)) | `DiskExpert`, `IoExpert` | `WorkloadExpert`, `QueryExpert`, `CpuExpert` | `None` | `None` |
| Missing indexes | [001505](groups/missing_indexes/dbpa-32-128-001505/diagnosis.md) ([baseline](../balanced-01/groups/missing_indexes/dbpa-32-128-001505/diagnosis.md)) | `DiskExpert`, `IoExpert` | `IoExpert`, `DiskExpert`, `WorkloadExpert` | `None` | `None` |
| Missing indexes | [001601](groups/missing_indexes/dbpa-32-128-001601/diagnosis.md) ([baseline](../balanced-01/groups/missing_indexes/dbpa-32-128-001601/diagnosis.md)) | `DiskExpert`, `IoExpert` | `IoExpert`, `DiskExpert`, `WorkloadExpert` | `None` | `None` |
| Missing indexes | [001696](groups/missing_indexes/dbpa-32-128-001696/diagnosis.md) ([baseline](../balanced-01/groups/missing_indexes/dbpa-32-128-001696/diagnosis.md)) | `DiskExpert`, `IoExpert` | `IoExpert`, `DiskExpert`, `WorkloadExpert` | `None` | `None` |
| Missing indexes | [001792](groups/missing_indexes/dbpa-32-128-001792/diagnosis.md) ([baseline](../balanced-01/groups/missing_indexes/dbpa-32-128-001792/diagnosis.md)) | `DiskExpert`, `IoExpert` | `IoExpert`, `DiskExpert`, `WorkloadExpert` | `None` | `None` |
| Excessive indexes | [003155](groups/too_many_indexes/dbpa-32-128-003155/diagnosis.md) ([baseline](../balanced-01/groups/too_many_indexes/dbpa-32-128-003155/diagnosis.md)) | `DiskExpert`, `IoExpert` | `WorkloadExpert`, `IoExpert`, `QueryExpert` | `None` | `None` |
| Excessive indexes | [003398](groups/too_many_indexes/dbpa-32-128-003398/diagnosis.md) ([baseline](../balanced-01/groups/too_many_indexes/dbpa-32-128-003398/diagnosis.md)) | `DiskExpert`, `IoExpert` | `WorkloadExpert`, `QueryExpert`, `IoExpert` | `None` | `None` |
| Excessive indexes | [003640](groups/too_many_indexes/dbpa-32-128-003640/diagnosis.md) ([baseline](../balanced-01/groups/too_many_indexes/dbpa-32-128-003640/diagnosis.md)) | `DiskExpert`, `IoExpert` | `IoExpert`, `DiskExpert`, `WorkloadExpert` | `None` | `None` |
| Excessive indexes | [003922](groups/too_many_indexes/dbpa-32-128-003922/diagnosis.md) ([baseline](../balanced-01/groups/too_many_indexes/dbpa-32-128-003922/diagnosis.md)) | `DiskExpert`, `IoExpert` | `WorkloadExpert`, `IoExpert`, `CpuExpert` | `None` | `None` |
| Concurrent writes or commits | [000929](groups/concurrent_writes/dbpa-32-128-000929/diagnosis.md) ([baseline](../balanced-01/groups/concurrent_writes/dbpa-32-128-000929/diagnosis.md)) | `IoExpert`, `WorkloadExpert` | `WorkloadExpert`, `IoExpert`, `QueryExpert` | `None` | `None` |
| Concurrent writes or commits | [001504](groups/concurrent_writes/dbpa-32-128-001504/diagnosis.md) ([baseline](../balanced-01/groups/concurrent_writes/dbpa-32-128-001504/diagnosis.md)) | `DiskExpert`, `IoExpert` | `WorkloadExpert`, `IoExpert`, `QueryExpert` | `None` | `None` |
| Concurrent writes or commits | [002549](groups/concurrent_writes/dbpa-32-128-002549/diagnosis.md) ([baseline](../balanced-01/groups/concurrent_writes/dbpa-32-128-002549/diagnosis.md)) | `DiskExpert`, `IoExpert` | `IoExpert`, `DiskExpert`, `WorkloadExpert` | `None` | `None` |
| Concurrent writes or commits | [003124](groups/concurrent_writes/dbpa-32-128-003124/diagnosis.md) ([baseline](../balanced-01/groups/concurrent_writes/dbpa-32-128-003124/diagnosis.md)) | `DiskExpert`, `IoExpert` | `WorkloadExpert`, `IoExpert`, `QueryExpert` | `None` | `None` |
