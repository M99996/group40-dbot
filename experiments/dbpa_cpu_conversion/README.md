# DBPA CPU conversion

These scripts use the PostgreSQL `32_128.7z` archive and the matching
published column and label lists. Run the numbered commands from the
repository root. The workflow uses Python 3.10 or newer and the Windows
libarchive `tar.exe` or `bsdtar` on other platforms. Verification uses the
project's NumPy and PyYAML dependencies.

```powershell
python -B experiments/dbpa_cpu_conversion/01_download.py --batch-name dbpa-32-128-01
python -B experiments/dbpa_cpu_conversion/02_inspect.py --batch-name dbpa-32-128-01
python -B experiments/dbpa_cpu_conversion/03_convert.py --batch-name dbpa-32-128-01
python -B experiments/dbpa_cpu_conversion/04_verify.py --batch-name dbpa-32-128-01
```

1. Fetch the pinned archive and author metadata and verify their fingerprints.
2. Read each member and record label, shape, clock, and sampling observations.
3. Convert each window to D-Bot evidence JSON, grouped into two compressed
   JSON Lines bundles. The separate reference index identifies the source
   member, record, label, and timing markers for each bundle line.
4. Check the exported values, clock offsets, provenance, and samples against
   the source and D-Bot's own metric reader.

Steps 1 and 2 can be repeated for the same batch. For a new conversion, use
a fresh batch name. Pull any existing case ID from the batch's reference
index and export it as a single JSON file for the per-case runner.

```powershell
python -B experiments/dbpa_cpu_conversion/03_convert.py --batch-name dbpa-32-128-01 --export-case dbpa-32-128-000001
```

The exported file is written inside the batch's `03_converted/inputs/cases/`.
The completed batch already provides three standalone examples.
[Results guide](../../results/dbpa_cpu_conversion/README.md)

## Full Luna smoke test

Step 5 checks the original heavy-workload and I/O saturation example
files through the normal D-Bot runner. It uses the restored Ada index
and the repository's Docker and PostgreSQL services. The run name
identifies a new experiment under the existing conversion batch.

```powershell
python -B experiments/dbpa_cpu_conversion/05_run_luna.py --batch-name dbpa-32-128-01 --run-name luna-04
python -B experiments/dbpa_cpu_conversion/06_compare_luna.py --batch-name dbpa-32-128-01 --before luna-03 --after luna-04
```

The script checks the original input fingerprints, saves the run protocol
and completed reports, and resumes by skipping completed cases in the
same run. Step 6 compares the saved metric requests, dispatches, tool
observations, retrievals, and final reports for the two selected runs.
[Original smoke test](../../results/dbpa_cpu_conversion/dbpa-32-128-01/05_luna_runs/luna-01/analysis.md) ·
[Alert-free retrieval and prompt timing retest](../../results/dbpa_cpu_conversion/dbpa-32-128-01/05_luna_runs/luna-02/analysis.md) ·
[Metric routing and final-report retest](../../results/dbpa_cpu_conversion/dbpa-32-128-01/05_luna_runs/luna-03/analysis.md) ·
[Retest for cases without recorded alerts](../../results/dbpa_cpu_conversion/dbpa-32-128-01/05_luna_runs/luna-04/analysis.md)

## Balanced 24-case evaluation

Step 7 freezes four windows per group. The groups cover normal operation,
measured high CPU, I/O bottlenecks, missing indexes, excessive indexes,
and concurrent writes or commits. Case selection uses the source time
windows, the recorded CPU evidence, and the fixed group quotas.

```powershell
python -B experiments/dbpa_cpu_conversion/07_balanced_evaluation.py prepare --batch-name dbpa-32-128-01 --run-name balanced-01
python -B experiments/dbpa_cpu_conversion/07_balanced_evaluation.py smoke --batch-name dbpa-32-128-01 --run-name balanced-01 --jobs 3
python -B experiments/dbpa_cpu_conversion/07_balanced_evaluation.py remaining --batch-name dbpa-32-128-01 --run-name balanced-01 --jobs 3
python -B experiments/dbpa_cpu_conversion/07_balanced_evaluation.py score --batch-name dbpa-32-128-01 --run-name balanced-01
```

Preparation verifies the original and extended metric records offline.
The 24 metrics include disk activity, PostgreSQL activity, user plus
system CPU, and the elapsed span of consecutive high-CPU samples.
The same fields are available in each group. Reference categories and
the group assignments belong to the protocol and remain outside the
evidence JSON.

The smoke phase runs one case per group and checks the metrics recorded
in both the expert and final-report requests. Each diagnosis runs in a
private runtime with copies of the frozen Ada index and its knowledge
catalog. The embedding audit verifies the pinned DBPA header for that
runtime's additional metric names. The remaining phase reuses completed
cases. Scoring verifies
the saved traces and writes a single `score.json`. Each case directory
contains its input, status, runner log, and saved diagnosis report.
[Combined evaluation report](../../results/dbpa_cpu_conversion/dbpa-32-128-01/06_balanced_evaluation/balanced-01/analysis.md)
