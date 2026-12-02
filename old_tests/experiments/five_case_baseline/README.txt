Five-case baseline workflow
==========================

Run from the repository root with Python 3.10 or later. Docker Desktop must be
running. The scripts resolve repository files from their own location.

Shared index build records are in results/knowledge_index/02_upstream_restored/.
The workflow reads their grouped paths without rebuilding the index.
For the action retry retest in this experiment family, see
experiments/five_case_baseline/action_retry_retest/README.txt.

01_prepare.py
  python -B experiments/five_case_baseline/01_prepare.py --batch-name evidence-only-01

  Creates results/five_case_baseline/evidence-only-01, copies the frozen protocol,
  hashes source files, checks the existing Ada index/build record, runs the
  offline input and scoring checks in the existing Docker image, checks
  nonsecret effective API settings, and starts PostgreSQL 12.5.
  This step makes no model or embedding requests and does not rebuild the index.

02_run_cases.py
  python -B experiments/five_case_baseline/02_run_cases.py --batch evidence-only-01

  Makes real, paid model and embedding requests. Runs all five cases in order,
  once per batch, using run_case.py and the frozen evidence-only inputs.
  Case 2 is run again as part of this batch; old results are not reused.
  Existing attempts are skipped, including failed or interrupted attempts.
  To repeat an attempted case, create a new batch and keep the old record.
  API access blocks stop the batch; ordinary diagnosis failures are retained
  while the remaining cases continue. Docker failures with no status stop it.

03_collect_and_score.py
  python -B experiments/five_case_baseline/03_collect_and_score.py --batch evidence-only-01

  Reads exact run directories from case status files, collects label responses
  and root-cause text, and calls the existing offline scorer with the batch's
  frozen protocol. No model requests. Missing/failed cases stay in the planned
  denominator. Missing or ambiguous label responses remain format failures.
  Existing predictions.json and score.json are never overwritten.
  Finish or stop step 02 before scoring. A score seals that batch's attempts.
  Successful scoring also generates analysis.txt in English and the supporting
  analysis-summary.json, using existing offline collectors and scoring tools.

  For an already scored batch, generate only the analysis:
  python -B experiments/five_case_baseline/03_collect_and_score.py --batch baseline-01 --analysis-only

  This mode validates saved inputs, raw records, the frozen protocol and scorer,
  and recomputed scores. It does not overwrite scores, update batch metadata, or call any
  model. Current workspace differences from historical source hashes are listed
  in the report; historical fingerprints are never rewritten to hide changes.
  Identical analysis output is left untouched. If review notes or reporting
  code changed, add --replace-analysis to replace derived analysis files only.
  Optional English editorial notes can be supplied in analysis-notes.json with
  general notes and per-case lists. These are separate from automatic statistics
  and are not an independent human or model-based accuracy evaluation.

Optional combined entry point
  python -B experiments/five_case_baseline/run_all.py --batch-name evidence-only-01

  Executes all three stages, including real model calls. Use a new batch name.
  Add --prepare-only to execute only stage 01.

Files for one batch
  results/five_case_baseline/<batch-name>/
    batch.json                 State, attempts, protocol/source hashes
    protocol.json              Frozen evaluation protocol snapshot
    01-offline-tests.log       Preparation test output
    01-runtime-*.json          Effective nonsecret preparation settings
    02-runtime-*.json          Effective settings checked before diagnosis
    case-1-status.json         Native status and exact run directory
    ...
    case-5-status.json
    predictions.json           Actual predictions and usage
    score.json                 Per-case and aggregate label agreement
    analysis.txt               Automatically generated English analysis
    analysis-summary.json      Statistics, provenance, and artifact hashes
    analysis-notes.json        Optional English editorial review notes

Full API/retrieval/console logs and reports stay under results/private/<run-id>/,
which remains ignored by Git. Runtime reports contain only key-presence flags,
never credentials. total_tokens counts recorded diagnosis responses; API-probe
tokens are separate and embedding usage remains in the original run artifacts.

Protocol v2 verifies the source case and the filtered diagnostic input with
separate hashes. Archived v1 batches verify the original input bytes recorded
for those runs. Run the following command for the input and scoring checks alone.
  python -B -m unittest discover -s experiments/offline_audit -p "test_offline_evaluation.py" -v

The workflow preserves existing model settings, retrieval behavior, detector
and Top 5 behavior, source cases, and scoring rules. It does not run Git.
Known evidence and detector limitations still apply; these are development-set
baseline results, not independent accuracy or causal validation.

Run batches sequentially because the native runtime is shared. A global
results/five_case_baseline/.diagnosis.lock prevents overlapping stage-02 runs
started through these scripts. If a process is forcibly terminated, inspect
Docker and the lock contents before manually removing a stale lock.

Offline workflow tests
  python -B -m unittest discover -s experiments/five_case_baseline -p "test_*.py" -v

These tests replace every Docker command with a local fake. They never start
Docker, connect to a database, query an index, or request model inference.
