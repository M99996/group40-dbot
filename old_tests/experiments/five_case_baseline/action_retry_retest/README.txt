Action retry retest
===================

Run these commands from the group40-dbot repository root in PowerShell. The
existing Docker Desktop Linux engine, runner image, PostgreSQL service, local
API configuration, and restored Ada index are used. Use a single new name for
all four steps. A prepared or completed batch name is reserved for that batch.

1. Prepare and validate offline.
   python -B experiments/five_case_baseline/action_retry_retest/01_prepare.py --batch-name action-retry-02

   Reuse baseline-01's source cases, scoring rules, and saved Ada build record.
   Freeze the v2 evidence-only inputs and current source. Run the offline input,
   scoring, and action-replay tests, and start PostgreSQL. This stage makes no
   model requests.

2. Run case 4 as a separate smoke test.
   python -B experiments/five_case_baseline/action_retry_retest/02_smoke_case_4.py --batch action-retry-02

   This starts one live diagnosis. It checks the saved diagnosis, action
   guidance, retry order and three-attempt limit. Read 02_smoke/analysis.txt
   and continue when it reports PASS. Compare action counts, blank outputs,
   retries and tokens with the old case 4. An observed label match is scored
   later. A recorded attempt is protected from a second paid invocation.

3. Run the formal five-case batch once.
   python -B experiments/five_case_baseline/action_retry_retest/03_run_five_cases.py --batch action-retry-02

   This uses the original five-case workflow and makes live API requests.
   The action-repair code, evidence-only inputs, Luna, Ada, retrieval threshold
   0.4, and evaluation protocol are used throughout. The smoke test is
   separate, so case 4 is run once more and exactly five runs enter scoring.
   A passing smoke and full batch together schedule six live diagnoses.

4. Score and compare offline.
   python -B experiments/five_case_baseline/action_retry_retest/04_score_and_compare.py --batch action-retry-02

   Compare each case with baseline-01 and save English results. New comparisons
   include the diagnostic input change relative to that archived baseline.
   If the full stage stopped after starting, step 04 can score the available records.
   The five-case denominator still includes failed and unrun cases. Scoring
   seals the batch, so complete remaining intended attempts first. Running
   step 04 again reads existing scores and reuses identical report files.

Result locations
----------------

  results/five_case_baseline/<batch-name>/
    batch.json, protocol.json, retest.json       Prepared batch and reference hashes
    01-offline-tests.log, 01-action-replay-tests.log
    02_smoke/
      attempt.json, runner-exit.json, case-4-status.json
      analysis-summary.json, analysis.txt       Case 4 checks and comparison
    case-1-status.json ... case-5-status.json   Formal five-case status
    predictions.json, score.json               Frozen-protocol results
    analysis-summary.json, analysis.txt         English five-case report
    04_comparison/
      comparison.json, analysis.txt             Before/after comparison

Raw requests, retrieval records and diagnosis logs remain under
results/private/<run-id>/. Follow artifacts_directory in each status file.

The comparison counts logged requests and responses, blank action responses,
parser retry messages, budget exhaustion, logged tool dispatches, retrieval
hits, elapsed time and tokens. A dispatch line is written before execution.
Retrieval hits provide separate evidence of returned knowledge. The legacy
prefix check is comparable across versions and can flag a fenced reply the
new parser accepts. Review saved diagnoses for evidence support separately
from label agreement. Each case contributes one run to the formal comparison.
