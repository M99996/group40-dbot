# Experiment scripts

The group names here match the [results guide](../results/README.md). Open the
script directory to see how a group runs and its results directory to see what
was recorded.
The [historical test index](affected_tests.md) identifies which scripts and
archived batches were used to investigate and verify each diagnosis issue.

| Scripts and configuration | Saved outputs |
| --- | --- |
| [Case 2 reproduction](case_2_reproduction/03_analysis/) | [Case 2 reports and retrieval comparisons](../results/case_2_reproduction/README.md) |
| [CPU metric verification](cpu_metric_verification/) | [CPU preparation, capture, verification, and analysis](../results/cpu_metric_verification/README.md) |
| [CPU evidence comparison](cpu_evidence_ablation/README.md) | [Recorded Case 2 and 5 comparisons](../results/cpu_evidence_ablation/README.md) |
| [DBPA CPU conversion](dbpa_cpu_conversion/README.md) | [Source inspection, converted inputs, and validation](../results/dbpa_cpu_conversion/README.md) |
| [Label extraction retest](label_extraction_retest/README.md) | [Prompt replays and full diagnoses for Cases 2 and 5](../results/label_extraction_retest/README.md) |
| [Knowledge index](knowledge_index/) | [Earlier Ada and restored upstream builds](../results/knowledge_index/README.md) |
| [Five-case baseline](five_case_baseline/README.txt) and [action retry retest](five_case_baseline/action_retry_retest/README.txt) | [Five-case batches](../results/five_case_baseline/) |
| [Offline audit](offline_audit/) | [November 26 audit and verification](../results/offline-audit-20261126/) |
| [Process evaluation](process_evaluation/README.md) | [Evidence-review rubric and human annotations](../results/process_evaluation/) |
| [Environment checks](environment_checks/) | `results/environment_checks/` |
| [Standalone diagnosis support](standalone_runs/) | `results/standalone_runs/` for status and `results/private/<run-id>/` for local raw records |

The CPU directory uses the same numbered steps as its results directory.
For the three saved Case 2 diagnoses, the shared runner produced the run
records and [03_analysis](case_2_reproduction/03_analysis/) contains the
comparison and retrieval audits. Environment and standalone status directories
are created when their commands run.

The shared entry points are [compose.yaml](compose.yaml) for the runner and
PostgreSQL, [run_case.py](run_case.py) for a single diagnosis, and
[evaluate_offline.py](evaluate_offline.py) for label scoring under the
[evaluation protocol](evaluation_protocol.json). Runtime preparation is in
[prepare_runtime.py](prepare_runtime.py), and [result_paths.py](result_paths.py)
defines the output locations used by multiple scripts.

The [project README](../README.md) gives the setup and single-run commands.
Historical batch records retain the source paths and hashes from the time of
the experiment.
