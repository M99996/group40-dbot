# Experiment Results

## Current Results

| Open this | What it shows |
| --- | --- |
| [Final evaluation](final_evaluation/final-02/README.md) | The 32 completed diagnoses, the SQL evidence comparison, and the automatic review of reported causes |
| [Metric routing retest](dbpa_cpu_conversion/dbpa-32-128-01/05_luna_runs/luna-03/analysis.md) | The first verified fix for CPU requests dispatched as memory, with the earlier `luna-02` run as the comparison |
| [DBPA evaluation](dbpa_cpu_conversion/README.md) | Converted inputs, the four Luna runs, and the two 24-case evaluations |
| [Five-case regression](five_case_baseline/current-regression-01/regression-review.md) | The five bundled cases replayed after the routing fix |
| [Read-only SQL evidence](sql_index_evidence/readonly-01/analysis.md) · [Controlled index diagnoses](sql_index_evidence/controlled-luna-01/analysis.md) | Checks of slow-query evidence, plans, and index catalogs, followed by two controlled PostgreSQL diagnoses |

## Earlier Runs and Supporting Records

- The [archive](archive/README.md) explains which files moved and links to older batches kept at the paths their comparison scripts use.
- The [issue index](affected_tests.md) points to the observations that exposed each problem and the retest that checked its repair.
- [Knowledge index builds](knowledge_index/README.md) and [CPU capture verification](cpu_metric_verification/README.md) record how evidence was prepared and checked.
- The [evidence rubric](process_evaluation/01_root_cause_rubric.md), [Case 5 review](process_evaluation/02_case_5_annotation.md), and [Cases 1–4 reviews](process_evaluation/03_cases_1_to_4_annotations.md) show how the evidence was assessed.

Use the [experiment scripts guide](../experiments/README.md) to find the script for each result. The [project README](../README.md) describes the setup and how to run a single case.

## New Runs

Standalone diagnostics write their status to `results/standalone_runs/latest-status.json` and their local raw records to `results/private/<run-id>/`. Batch workflows may specify a different status path. Environment and knowledge checks create `results/environment_checks/` when run. The vector stores live under `.runtime/`.

The [Case 2 guide](case_2_reproduction/README.md) covers the three earlier runs and their local records. [Case 2](case_2_reproduction/relocation.json), [knowledge index](knowledge_index/relocation.json), and [CPU capture](cpu_metric_verification/relocation.json) retain the path and hash records from their earlier organization.
