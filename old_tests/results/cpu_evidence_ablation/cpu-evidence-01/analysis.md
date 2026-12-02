# CPU evidence comparison for Cases 2 and 5

Both archived cases contain zero usable CPU utilization samples.
Masking a CPU series produced byte-identical inputs in both cases. The
effect of having a measured CPU series remains untested.

## Observed results

| Case | CPU samples recorded and masked | CPU alert value recorded and masked | CPU claim process credit |
| --- | --- | --- | --- |
| 2 | 0 to 0 | 99% to withheld | 0 in all variants |
| 5 | 0 to 0 | Absent in both inputs | 0 in all variants |

### Case 2

The original CPU check returned `missing_data` with a separate 99%
alert annotation. The numeric mask removes the value from the alert
text and from the tool's `alert_observations`. The CPU alert type,
70% threshold, load, process counts, and workload remain available.
The archived report's claim about the exact reading can be checked
only in the recorded input. CPU contention stays unconfirmed in both
conditions. The fixed `CPU CONTENTION` label is extra under the frozen
reference, which lists `highly deletes`.

### Case 5

The alert concerns normalized load, and both CPU masks leave its
input byte-identical. The fixed CPU contention label matches the
reference and earns zero process credit. Load and runnable activity
support investigating system pressure, while measured utilization
and attribution to the SQL workload remain unavailable.

The comparison replays native evidence handling and holds the saved
report and labels fixed. The output measures evidence availability,
with zero new diagnostic model or embedding requests.
[Saved reports](../../five_case_baseline/action-retry-01/analysis.txt) ·
[Process rubric](../../process_evaluation/01_root_cause_rubric.md)

Use [comparison.json](comparison.json) for the input hashes, actual
tool returns, and exact fields changed. Identical conditions refer
to the same saved input file.
