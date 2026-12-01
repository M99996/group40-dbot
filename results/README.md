# Results: follow each experiment

Start with [the case-2 reproduction](case_2_reproduction/README.md).
Its three historical diagnoses and supporting records are now together,
organized by preparation, runs, analysis, and checkpoint.
See the [experiment scripts guide](../experiments/README.md) for the
corresponding script directories.
Use the [historical tests index](affected_tests.md) to find the batches
affected by each diagnosed issue and the retest associated with each fix.

## Case 2: three runs of the same input case

| Step | Open this |
| --- | --- |
| Why it was done, what ran, results, and interpretation (Chinese) | [结果分析.txt](case_2_reproduction/03_analysis/结果分析.txt) |
| Preparation and component checks | [01_prepare/](case_2_reproduction/01_prepare/) |
| First MPNet report | [diagnosis.md](case_2_reproduction/02_runs/01_mpnet/diagnosis.md) |
| Intermediate Ada report | [diagnosis.md](case_2_reproduction/02_runs/02_ada/diagnosis.md) |
| Restored upstream report | [diagnosis.md](case_2_reproduction/02_runs/03_upstream_restored/diagnosis.md) |
| Restored run summary | [summary.json](case_2_reproduction/02_runs/03_upstream_restored/summary.json) |
| Comparisons and retrieval/label investigations | [03_analysis/](case_2_reproduction/03_analysis/) |
| Original/current locations and hashes | [relocation.json](case_2_reproduction/relocation.json) |

The three completed diagnoses all analyze testing_cases_2. There are also six
earlier check-only, failed, or API-blocked attempts under 01_prepare/private/.
Each completed run's original local records are in that run's private/ directory.
All of those private directories remain excluded from Git. Public report copies
and summaries provide entry points in a downloaded checkout.

## Other experiments and shared resources

| Location | Purpose |
| --- | --- |
| [knowledge_index/](knowledge_index/README.md) | Two saved knowledge builds, grouped by setup, with build records and Chinese result analysis |
| [cpu_metric_verification/](cpu_metric_verification/README.md) | Separate CPU capture and metric verification, grouped by preparation, capture, verification, and analysis |
| [cpu_evidence_ablation/](cpu_evidence_ablation/README.md) | Offline CPU evidence and live Luna comparisons for recorded Cases 2 and 5 |
| [dbpa_cpu_conversion/](dbpa_cpu_conversion/README.md) | DBPA PostgreSQL archive, schema audit, converted CPU windows, and native reader checks |
| [label_extraction_retest/](label_extraction_retest/README.md) | Reporter prompt comparison, paired replays, and full diagnosis checks for Cases 2 and 5 |
| [offline-audit-20261126/](offline-audit-20261126/) | Five-case data audit, retrospective case-2 scoring, and scorer checks |
| [five_case_baseline/](five_case_baseline/) | [Historical baseline](five_case_baseline/baseline-01/analysis.txt) and [current five-case regression](five_case_baseline/current-regression-01/regression-review.md) |
| [Action retry retest](../experiments/five_case_baseline/action_retry_retest/README.txt) | New batches under five_case_baseline/ with a separate case-4 smoke check and English before/after comparison |
| [process_evaluation/](process_evaluation/) | [Per-root-cause scoring rubric](process_evaluation/01_root_cause_rubric.md), [Case 5 annotation](process_evaluation/02_case_5_annotation.md), and [Cases 1–4 annotations](process_evaluation/03_cases_1_to_4_annotations.md) |
| private/ | Default destination for new raw diagnosis runs; historical case-2 runs have moved into their experiment |

The shared index corpus files are read by current scripts from knowledge_index/.
Producers and consumers use the grouped paths in experiments/result_paths.py.
The actual vector stores remain under .runtime/. The five-case workflow is described in
[README.txt](../experiments/five_case_baseline/README.txt).

## New runs

New standalone diagnoses default to results/standalone_runs/latest-status.json and save
their raw records under results/private/<run-id>/. A workflow may pass its own
status-output path. Historical status snapshots inside case_2_reproduction
remain separate from new runs. Saved summaries are snapshots, so compare run IDs.
Standalone environment and knowledge checks write to results/environment_checks/.
These directories appear when the corresponding commands run.

The case-2 experiment was organized on 2026-11-27, covering 78 existing artifacts.
The knowledge/CPU grouping covered another 22 existing artifacts. Raw inputs,
measurements, reports, and logs retained their bytes. Public path metadata was
updated where required, with hashes recorded in each relocation.json.
No model or embedding requests were made. See [the root README](../README.md) for setup.
