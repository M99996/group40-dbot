# db-gpt-original

## Test purpose

Run the five built-in DB-GPT cases through D-Bot and compare the emitted labels with the supplied references.

## Results

Run status **completed**.

| Item | Condition | Status | Predicted labels | Reference labels | Label match | Searches with hits | Trace review | Seconds | Details |
| --- | --- | --- | --- | --- | --- | --- | --- | --- | --- |
| db-gpt-01 | Original DB-GPT case 1 | completed | None | FETCH_LARGE_DATA, CORRELATED SUBQUERY | mismatch | 12/12 | verified | 240.575 | [Diagnosis](private/db-gpt-01/diagnosis.md) [Log](private/db-gpt-01/console.log) [Trace review](private/db-gpt-01/trace-review.json) |
| db-gpt-02 | Original DB-GPT case 2 | completed | None | highly deletes | mismatch | 8/8 | verified | 210.933 | [Diagnosis](private/db-gpt-02/diagnosis.md) [Log](private/db-gpt-02/console.log) [Trace review](private/db-gpt-02/trace-review.json) |
| db-gpt-03 | Original DB-GPT case 3 | completed | None | too many indexes | mismatch | 14/14 | verified | 241.350 | [Diagnosis](private/db-gpt-03/diagnosis.md) [Log](private/db-gpt-03/console.log) [Trace review](private/db-gpt-03/trace-review.json) |
| db-gpt-04 | Original DB-GPT case 4 | completed | None | highly concurrent commits or highly concurrent inserts | mismatch | 13/14 | verified | 203.019 | [Diagnosis](private/db-gpt-04/diagnosis.md) [Log](private/db-gpt-04/console.log) [Trace review](private/db-gpt-04/trace-review.json) |
| db-gpt-05 | Original DB-GPT case 5 | completed | None | POOR JOIN PERFORMANCE, CPU CONTENTION | mismatch | 9/9 | verified | 216.090 | [Diagnosis](private/db-gpt-05/diagnosis.md) [Log](private/db-gpt-05/console.log) [Trace review](private/db-gpt-05/trace-review.json) |

Label matches compare normalized sets of labels. Trace review checks the saved tool and evidence records.

## Process evaluation

Review status **completed**. Recorded verdicts **5/5**.

[Reviewer protocol](private/process_review/protocol.json)

Explicit empty predictions received **3** justified, **2** material evidence omission, **0** unjustified, and **0** not assessable verdicts.

Mean HEval-style score **0.000** over **5** cases with reference causes and complete evidence reviews.

| Item | Assessment | Supported / Emitted causes | HEval-style | Details |
| --- | --- | --- | --- | --- |
| db-gpt-01 | material evidence omitted | — | 0.000 | [Verdict](private/process_review/verdicts/37a0f1be5b18.json) |
| db-gpt-02 | material evidence omitted | — | 0.000 | [Verdict](private/process_review/verdicts/e65738e95bf3.json) |
| db-gpt-03 | justified abstention | — | 0.000 | [Verdict](private/process_review/verdicts/e5252a4a4276.json) |
| db-gpt-04 | justified abstention | — | 0.000 | [Verdict](private/process_review/verdicts/35aa07f65673.json) |
| db-gpt-05 | justified abstention | — | 0.000 | [Verdict](private/process_review/verdicts/dddd86e89dac.json) |

## Summary

All five built-in DB-GPT cases finished, and retrievals returned hits in each. D-Bot’s emitted labels mismatched the supplied references in all five cases; the predicted-label lists were empty. That mismatch does not by itself show whether the diagnosis process was correct.

The reports generally described observed system activity but said the evidence did not establish its cause. They noted missing or unusable CPU time series in several cases, and often lacked baselines, capacity context, units, or timing needed to interpret the metrics. Workload observations—such as repeated deletes in case 2 and inserts in case 4—were possible contributors, not confirmed causes. The excerpts provided do not establish the reference diagnoses.

Summary source `gpt-6-luna`.

## Cost

Wall time **1243.114 s** for the recorded run stages.

| Stage | API calls | Input tokens | Output tokens | Total tokens |
| --- | --- | --- | --- | --- |
| Diagnosis | 270 | 564,457 | 43,584 | 608,041 |
| Embedding | 57 | 686 | 0 | 686 |
| Summary | 1 | 2,616 | 144 | 2,760 |
| Process review | 5 | 38,444 | 2,878 | 41,322 |
| Total | 333 | 606,203 | 46,606 | 652,809 |

Token counts come from the API responses. Calls are recorded at the SDK level. HTTP retries inside the SDK are included in elapsed time.
