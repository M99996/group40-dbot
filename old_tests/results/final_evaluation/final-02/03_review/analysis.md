# Final DBPA evaluation

The evaluation completed all **32 planned diagnoses**. The smoke stage contributed 10 runs. The remaining stage added 18 historical DBPA windows and four runs from two controlled SQL pairs. The DBPA windows use archived telemetry. The SQL pairs use separate PostgreSQL 12.5 recordings.

All accepted diagnosis requests used `gpt-6.2-sol` with low reasoning effort, verified from the request logs. Retrieval used `text-embedding-ada-002` at the frozen distance threshold of 0.4. The remaining stage ran two diagnoses at a time and staggered startup until each input had its own artifact directory. All 32 completed runs had valid label output. The 28 returns of `None` were explicit empty predictions.

[Frozen protocol](../01_prepared/protocol.json) · [Smoke summary](../02_runs/smoke-summary.json) · [SQL provenance](../01_prepared/sql_supplements.json)

## Historical DBPA windows

| Group | Completed | Valid empty outputs | Exact label sets | Normal false positives |
| --- | ---: | ---: | ---: | ---: |
| normal | 4 | 4 | — | 0/4 |
| high_cpu | 4 | 4 | — | — |
| io_bottleneck | 4 | 4 | 0/4 | — |
| missing_indexes | 4 | 4 | 0/4 | — |
| too_many_indexes | 4 | 4 | 0/4 | — |
| concurrent_writes | 4 | 4 | 0/4 | — |

All 24 planned metrics reached each of the three diagnostic stages in every historical case. The expert coverage is measured across the expert requests for the case. The historical fault reference labels matched in **0/16** windows. The reference labels describe the injected scenarios. The recorded measurements exposed symptoms and left a gap between those symptoms and a statement-level or resource-level cause. For example, case `dbpa-32-128-001502` flagged inserts, active connections, and blocked processes. The report treated concurrent writes as a hypothesis because the timing of the peaks and the relevant backend waits were unavailable. [Concurrent writes example](../02_runs/dbpa/concurrent_writes/dbpa-32-128-001502/diagnosis.md)

The four high-CPU reports identified sustained demand. The measured peak of user plus system CPU ranged from **86.427% to 87.103%** and the detected streak lasted **50 to 55 seconds**. The reports left CPU saturation, scheduler contention, and process attribution unconfirmed. The report interpretation was checked separately from fault-label agreement. [High-CPU example](../02_runs/dbpa/high_cpu/dbpa-32-128-003865/diagnosis.md)

## Controlled SQL evidence pairs

| Capture | Metrics only | Full evidence | Measured contrast |
| --- | --- | --- | --- |
| `sql-01` | [`[]`](../02_runs/sql_pairs/missing_indexes/sql-01-a/diagnosis.md) | [`missing indexes`](../02_runs/sql_pairs/missing_indexes/sql-01-b/diagnosis.md) | The sequential scan filtered 119,999 rows. Median lookup latency was 5.613 ms versus 0.172–0.182 ms in the indexed controls. [Capture](../sql_capture/lookup-02/observed/capture.json) |
| `sql-02` | [`[]`](../02_runs/sql_pairs/missing_indexes/sql-02-a/diagnosis.md) | [`missing indexes`](../02_runs/sql_pairs/missing_indexes/sql-02-b/diagnosis.md) | The sequential scan filtered 319,999 rows. Median lookup latency was 14.861 ms versus 0.170–0.184 ms in the indexed controls. [Capture](../sql_capture/lookup-03/observed/capture.json) |
| `sql-03` | [`[]`](../02_runs/sql_pairs/too_many_indexes/sql-03-a/diagnosis.md) | [`too many indexes`](../02_runs/sql_pairs/too_many_indexes/sql-03-b/diagnosis.md) | Eight duplicate indexes increased update WAL per statement by about 6.7×. The row lookup used the same index in each window. [Capture](../sql_capture/update-02/observed/capture.json) |
| `sql-04` | [`[]`](../02_runs/sql_pairs/too_many_indexes/sql-04-a/diagnosis.md) | [`too many indexes`](../02_runs/sql_pairs/too_many_indexes/sql-04-b/diagnosis.md) | Sixteen duplicate indexes increased update WAL per statement by about 12.3×. The row lookup used the same index in each window. [Capture](../sql_capture/update-03/observed/capture.json) |

All four metrics-only runs abstained. All four full-evidence runs reproduced the reference label. Each pair kept its incident metrics fixed. The full-evidence input added the recorded SQL, plans, index catalog, and matched workload comparisons. The run traces verified delivery to the experts and final reporter. The measured result therefore applies to the evidence package as a whole. The update fixtures combine the maintenance cost of additional indexes and the loss of eligibility for heap-only tuple updates. Their measured WAL and latency changes describe the combined effect under these fixtures. The controlled cluster disabled full-page writes for the WAL comparison.

The index expert was absent in all eight historical index cases. It was assigned to both full-evidence lookup cases. The two full-evidence update runs reached the expected index conclusion with the workload, query, and I/O experts. The comparison measures the end-to-end system with the supplied evidence.

## Evidence review

GPT-6 Luna reviewed all four distinct emitted causes using the final analyses and trace-verified observations. Reference labels were withheld during review and joined afterward for scoring. All four causes earned a `supported` verdict. The supporting catalog, plans, and measured contrasts were also checked against the recorded fixtures.

The 4/4 support rate applies to emitted causes. The mean HEval-style score was **0.00** for the 16 labeled historical fault windows, **0.00** for the four metrics-only runs, and **1.00** for the four full-evidence runs. The controlled results describe these four index fixtures on PostgreSQL 12.5.

[Trace and label scores](score.json) · [Evidence review packets](review_packets.json) · [Per-cause verdicts](verdicts.json) · [Scoring rubric](../../../process_evaluation/01_root_cause_rubric.md)
