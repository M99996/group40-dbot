# Label extraction retest

The comparison uses the four saved Cases 2 and 5 reports from the
[CPU evidence experiment](../../results/cpu_evidence_ablation/luna-ab-01/analysis.md).
Run the commands from the repository root with a fresh batch name. Preparation
requires the local archive tag `baseline-before-label-extraction-20261129`
and the original API logs under `results/private/`. Live steps use the
configured Luna API key and repository Docker runner. The complete diagnoses
also use the existing Ada index and the Compose PostgreSQL service.

```powershell
python -B experiments/label_extraction_retest/01_prepare.py --batch-name label-prompt-02
docker compose -f experiments/compose.yaml run --rm --pull never --no-deps runner python -B experiments/label_extraction_retest/02_replay_labels.py --batch-name label-prompt-02
python -B experiments/label_extraction_retest/03_run_cases.py --batch-name label-prompt-02
```

1. Freeze the input and request fingerprints, expected labels under the new
   rule, and the diff between the two rendered prompts.
2. Replay each archived label request twice per prompt with the same report,
   context, allowed labels, and model settings. Replay two synthetic cases
   with an affirmed cause once per prompt.
3. Run the standard diagnostic entry point once per original test case with
   the revised reporter and verify the prompt in the saved API trace.

The live scripts skip completed responses or diagnoses for the selected
batch. [Results and file locations](../../results/label_extraction_retest/README.md)
