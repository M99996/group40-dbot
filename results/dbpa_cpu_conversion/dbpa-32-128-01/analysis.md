# DBPA PostgreSQL monitoring windows in D-Bot format

The official `32_128.7z` file contains 10 members in `single/`, including
the normal control, and nine in `compound/`. The 19 members contain 4,718
windows and 103,716 sampling rows. The exact archive, published metric and
label lists, and author README are in [01_source](01_source/).
[Upstream dataset](https://github.com/hjhhsy120/DBPA_dataset/blob/main/32_128.7z) ·
[Pinned source fingerprints](01_source/source_manifest.json)

## Observed record format

Among the 4,718 stored records, 1,760 have the form `[samples, label]` and
2,958 have the form `[samples, markers, label]`. Each sample row begins
with a Python `datetime` value followed by 110 numeric metric columns.
The timestamps have whole seconds and no timezone. Five seconds is the
most common sampling interval. Six rows repeat the preceding timestamp in
their respective windows. The converter preserves those rows and their
order. [Schema audit](02_audit/schema.json) ·
[Upstream metric columns](https://github.com/hjhhsy120/DBPA/blob/main/evaluation/head.txt)

## Conversion to D-Bot evidence

Each output uses the full source window. The first recorded timestamp
becomes second 0 and all later timestamps are expressed as their measured
offset from it. The reference index retains the original wall-clock window,
and the offsets recover the wall-clock time of every sample. D-Bot expects
numeric window times. These outputs use an elapsed-time clock, so a future
full diagnosis may display its report date relative to the Unix epoch.

| Source data | D-Bot field |
| --- | --- |
| `total_cpu_usage_usr` | `metric_series.cpu_usage`, in percent |
| `total_cpu_usage_sys`, `idl`, `wai`, and `stl` | Separate CPU system, idle, I/O wait, and steal series |
| `procs_run`, `procs_blk`, and `load_avg_1m/5m/15m` | `exceptions.cpu` running and blocked processes, plus the three load averages |

The mapping retains the DBPA measurements and sampling cadence. The
archive retains all 110 original columns for later use. The audited
records supply numeric monitoring data with no alert payloads, SQL text,
or execution plans. Their corresponding alert and SQL fields are empty in
the D-Bot files. References retain the raw DBPA labels, including labels
from compound members, and the original marker lists. They are stored
separately from the evidence. [Conversion summary](03_converted/conversion_summary.json) ·
[D-Bot CPU definition](../../../third_party/DB-GPT/prometheus_service_docker/prometheus_metrics.yaml)

## Sample

The first window from `single/fault3_data.pickle` contains 25 observations
from source wall clock `2022-03-29 10:05:18` over 120 seconds. Its raw DBPA
reference is `3` (Heavy Workload). The standalone D-Bot input starts with
the observations below. [Full case](03_converted/inputs/examples/dbpa-32-128-001793.json)

| Recorded wall clock | Elapsed seconds | User CPU (%) |
| --- | ---: | ---: |
| 10:05:18 | 0 | 1.05 |
| 10:05:23 | 5 | 1.893 |
| 10:05:28 | 10 | 1.845 |

## Verification

The export covers 3,790 windows in the single and normal bundle and 928 in
the compound bundle. All 4,718 inputs passed the project's evidence
projection. The native metric reader recovered their CPU series and load
and process context with the expected values. The three sample windows
also ran through the metric detector offline.
[Verification record](04_verification/verification.json)
