# db-gpt-original

## Test purpose

Run the five built-in DB-GPT cases through D-Bot and compare the emitted labels with the supplied references.

## Results

Run status **failed**.

| Item | Condition | Status | Predicted labels | Reference labels | Label match | Searches with hits | Trace review | Seconds | Details |
| --- | --- | --- | --- | --- | --- | --- | --- | --- | --- |
| db-gpt-01 | Original DB-GPT case 1 | failed | — | FETCH_LARGE_DATA, CORRELATED SUBQUERY | — | — | incomplete | 13.793 | [Log](private/db-gpt-01/console.log) [Trace review](private/db-gpt-01/trace-review.json) D-Bot exited with an error. See the console log. |
| db-gpt-02 | Original DB-GPT case 2 | failed | — | highly deletes | — | — | incomplete | 10.335 | [Log](private/db-gpt-02/console.log) [Trace review](private/db-gpt-02/trace-review.json) D-Bot exited with an error. See the console log. |
| db-gpt-03 | Original DB-GPT case 3 | failed | — | too many indexes | — | — | incomplete | 10.391 | [Log](private/db-gpt-03/console.log) [Trace review](private/db-gpt-03/trace-review.json) D-Bot exited with an error. See the console log. |
| db-gpt-04 | Original DB-GPT case 4 | failed | — | highly concurrent commits or highly concurrent inserts | — | — | incomplete | 10.286 | [Log](private/db-gpt-04/console.log) [Trace review](private/db-gpt-04/trace-review.json) D-Bot exited with an error. See the console log. |
| db-gpt-05 | Original DB-GPT case 5 | failed | — | POOR JOIN PERFORMANCE, CPU CONTENTION | — | — | incomplete | 10.338 | [Log](private/db-gpt-05/console.log) [Trace review](private/db-gpt-05/trace-review.json) D-Bot exited with an error. See the console log. |

Label matches compare normalized sets of labels. Trace review checks the saved tool and evidence records. The report's causal reasoning requires a separate assessment.

## Summary

0 of 5 items finished successfully. See the results table and logs for details.

Summary source `tool`.

## Cost

Wall time **148.901 s** through the end of the summary step.

| Stage | API calls | Input tokens | Output tokens | Total tokens |
| --- | --- | --- | --- | --- |
| Diagnosis | 5 | Unavailable | Unavailable | Unavailable |
| Embedding | 0 | 0 | 0 | 0 |
| Summary | 0 | 0 | 0 | 0 |
| Total | 5 | Unavailable | Unavailable | Unavailable |

Token counts come from the API responses. Calls are recorded at the SDK level. HTTP retries inside the SDK are included in elapsed time.
