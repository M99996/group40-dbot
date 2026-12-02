# db-gpt-original

## Test purpose

Run the five built-in DB-GPT cases through D-Bot and compare the emitted labels with the supplied references.

## Results

Run status **completed**.

| Item | Condition | Status | Predicted labels | Reference labels | Label match | Searches with hits | Trace review | Seconds | Details |
| --- | --- | --- | --- | --- | --- | --- | --- | --- | --- |
| db-gpt-01 | Original DB-GPT case 1 | completed | None | FETCH_LARGE_DATA, CORRELATED SUBQUERY | mismatch | 18/18 | verified | 233.111 | [Diagnosis](private/db-gpt-01/diagnosis.md) [Log](private/db-gpt-01/console.log) [Trace review](private/db-gpt-01/trace-review.json) |
| db-gpt-02 | Original DB-GPT case 2 | completed | None | highly deletes | mismatch | 10/10 | verified | 215.609 | [Diagnosis](private/db-gpt-02/diagnosis.md) [Log](private/db-gpt-02/console.log) [Trace review](private/db-gpt-02/trace-review.json) |
| db-gpt-03 | Original DB-GPT case 3 | completed | None | too many indexes | mismatch | 14/14 | verified | 215.644 | [Diagnosis](private/db-gpt-03/diagnosis.md) [Log](private/db-gpt-03/console.log) [Trace review](private/db-gpt-03/trace-review.json) |
| db-gpt-04 | Original DB-GPT case 4 | completed | None | highly concurrent commits or highly concurrent inserts | mismatch | 9/10 | verified | 201.342 | [Diagnosis](private/db-gpt-04/diagnosis.md) [Log](private/db-gpt-04/console.log) [Trace review](private/db-gpt-04/trace-review.json) |
| db-gpt-05 | Original DB-GPT case 5 | completed | None | POOR JOIN PERFORMANCE, CPU CONTENTION | mismatch | 15/15 | verified | 214.530 | [Diagnosis](private/db-gpt-05/diagnosis.md) [Log](private/db-gpt-05/console.log) [Trace review](private/db-gpt-05/trace-review.json) |

Label matches compare normalized sets of labels. Trace review checks the saved tool and evidence records. The report's causal reasoning requires a separate assessment.

## Summary

All five built-in DB-GPT cases completed, and retrieval results included hits for each case. The emitted labels matched none of the supplied reference labels; the predicted label lists were empty in all five cases. That label comparison does not verify how the diagnoses were reached.

The reports generally described observations rather than establishing root causes. They noted signs such as elevated load or runnable processes in some cases, intermittent blocking in others, and disk activity with limited context. The reports did not establish the reference diagnoses: CPU time-series evidence was missing in several cases, and units, baselines, host capacity, timing, or process and query details were often unavailable. These gaps leave proposed causes uncertain.

Summary source `gpt-6-luna`.

## Cost

Wall time **1178.492 s** through the end of the summary step.

| Stage | API calls | Input tokens | Output tokens | Total tokens |
| --- | --- | --- | --- | --- |
| Diagnosis | 274 | 546,273 | 43,626 | 589,899 |
| Embedding | 67 | 691 | 0 | 691 |
| Summary | 1 | 2,585 | 139 | 2,724 |
| Total | 342 | 549,549 | 43,765 | 593,314 |

Token counts come from the API responses. Calls are recorded at the SDK level. HTTP retries inside the SDK are included in elapsed time.
