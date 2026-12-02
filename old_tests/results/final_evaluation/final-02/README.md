# Final Evaluation

Start with the [results and interpretation](03_review/analysis.md). The batch completed 24 historical DBPA diagnoses and eight diagnoses from four paired PostgreSQL cases.

| Stage | Saved files | Script |
| --- | --- | --- |
| Capture SQL evidence | [SQL capture protocol](sql_capture/protocol.json) and [recordings](sql_capture/) | [01_capture_sql.py](../../../experiments/final_evaluation/01_capture_sql.py) |
| Prepare inputs | [Frozen protocol](01_prepared/protocol.json), [SQL provenance](01_prepared/sql_supplements.json), and [prepared inputs](01_prepared/) | [02_prepare.py](../../../experiments/final_evaluation/02_prepare.py) |
| Run diagnoses | [DBPA reports](02_runs/dbpa/), [paired SQL reports](02_runs/sql_pairs/), and [smoke summary](02_runs/smoke-summary.json) | [03_run.py](../../../experiments/final_evaluation/03_run.py) |
| Collect traces and score labels | [Review packets](03_review/review_packets.json) | [04_collect_and_score.py](../../../experiments/final_evaluation/04_collect_and_score.py) |
| Review evidence | [Per-cause verdicts](03_review/verdicts.json) | [05_review_process.py](../../../experiments/final_evaluation/05_review_process.py) |
| Combine labels and evidence | [Scores](03_review/score.json) and [analysis](03_review/analysis.md) | Run step 04 again with `--reviews` pointing to the verdict file |

The [preflight records](preflight/) and top-level runtime check JSON files document the checks around execution. Each case directory holds its own diagnosis and status. The status identifies the local raw traces.
