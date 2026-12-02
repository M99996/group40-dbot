# DBPA PostgreSQL CPU conversion

The [dbpa-32-128-01 batch](dbpa-32-128-01/analysis.md) contains a locally
downloaded copy of the authors' PostgreSQL `32_128.7z` archive and
converts 4,718 monitoring windows for D-Bot's evidence reader.

| Step | Contents |
| --- | --- |
| [01_source](dbpa-32-128-01/01_source/) | Pinned archive, author README, metric names, label names, and [source fingerprints](dbpa-32-128-01/01_source/source_manifest.json) |
| [02_audit](dbpa-32-128-01/02_audit/schema.json) | Observed record layouts, time representation, source counts, and metric mappings |
| [03_converted](dbpa-32-128-01/03_converted/conversion_summary.json) | Separate single and compound evidence bundles, a reference index, and [standalone examples](dbpa-32-128-01/03_converted/inputs/examples/) |
| [04_verification](dbpa-32-128-01/04_verification/verification.json) | Checks of the source, all converted inputs, and native D-Bot reads |
| [05_luna_runs](dbpa-32-128-01/05_luna_runs/) | [Original smoke test](dbpa-32-128-01/05_luna_runs/luna-01/analysis.md), [alert-free retrieval and timing retest](dbpa-32-128-01/05_luna_runs/luna-02/analysis.md), [metric routing and final-report retest](dbpa-32-128-01/05_luna_runs/luna-03/analysis.md), and [retest for cases without recorded alerts](dbpa-32-128-01/05_luna_runs/luna-04/analysis.md) |
| [06_balanced_evaluation](dbpa-32-128-01/06_balanced_evaluation/) | The [24-case evaluation](dbpa-32-128-01/06_balanced_evaluation/balanced-01/analysis.md) and the [expert-routing retest](dbpa-32-128-01/06_balanced_evaluation/role-routing-01/analysis.md) on the same windows |

The exact downloads and the full compressed bundles are local artifacts
with their fingerprints recorded in the batch. The base conversion keeps
three standalone examples. The balanced evaluation keeps its 24 selected
and extended inputs alongside their corresponding reports.
[Reproduction commands](../../experiments/dbpa_cpu_conversion/README.md)
