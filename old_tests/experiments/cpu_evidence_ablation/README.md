# CPU evidence comparison

Run the recorded-case comparison from the repository root.

```powershell
python -B experiments/cpu_evidence_ablation/01_compare_recorded.py --batch-name cpu-evidence-02
```

This step verifies the saved Case 2 and 5 records from `action-retry-01`,
builds evidence-only inputs, and replays D-Bot's CPU check offline. It
requires those local raw records in `results/private/` and the existing
Python dependencies for the offline audit. The [results group](../../results/cpu_evidence_ablation/)
contains the input, protocol, and report for each completed batch.

## Live Luna comparison

The live batch runs Case 2 with the reported CPU value in arm A and with
that value withheld in arm B. Both Case 5 arms use identical recorded
input bytes. Each arm makes one fresh diagnosis. The original cases lack
measured CPU time series.

```powershell
python -B experiments/cpu_evidence_ablation/02_run_luna.py --batch-name luna-ab-02
python -B experiments/cpu_evidence_ablation/03_compare_luna.py --batch-name luna-ab-02
```

The runner uses the existing Docker image, PostgreSQL, Ada index, and local
model configuration. It freezes the input hashes and runtime source
fingerprint, saves each attempt, and skips completed arms on resume.
The collector reads the private records and writes `comparison.json` in
the named batch.
