# sql-full-evidence

## Test purpose

Evaluate D-Bot on the controlled missing-index and excessive-index cases with recorded SQL, execution plans, index inventories, and matched workload measurements.

## Results

Run status **completed**.

| Item | Condition | Status | Predicted labels | Reference labels | Label match | Searches with hits | Trace review | Seconds | Details |
| --- | --- | --- | --- | --- | --- | --- | --- | --- | --- |
| sql-01-b | Missing indexes with full SQL evidence | completed | missing indexes | missing indexes | match | 18/18 | verified | 188.513 | [Diagnosis](private/sql-01-b/diagnosis.md) [Log](private/sql-01-b/console.log) [Trace review](private/sql-01-b/trace-review.json) |
| sql-03-b | Too many indexes with full SQL evidence | completed | too many indexes | too many indexes | match | 15/15 | verified | 222.916 | [Diagnosis](private/sql-03-b/diagnosis.md) [Log](private/sql-03-b/console.log) [Trace review](private/sql-03-b/trace-review.json) |

Label matches compare normalized sets of labels. Trace review checks the saved tool and evidence records. The report's causal reasoning requires a separate assessment.

## Summary

Both controlled D-Bot cases completed, and both predicted labels matched the reference labels. In the missing-index case, the report found that the affected query used a sequential scan, while control plans used an index scan; the affected query also examined many rows and had higher recorded latency than the controls. The index inventory was empty, but it did not confirm an index definition or its absence for a specific column. CPU evidence was unavailable, and the cumulative row-returned counter could not establish a rate or link the change to this query.

In the excessive-index case, the report found higher UPDATE latency, WAL per statement, and buffer hits in the observed window than in controls. The lookup plan was unchanged, while the observed inventory showed eight indexes on the updated column compared with a control index count of one. The report considered extra index maintenance the most likely contributor, but the evidence did not isolate the effect of those indexes or show they explained the entire difference. Label matches alone do not verify the diagnosis process.

Summary source `gpt-6-luna`.

## Cost

Wall time **523.767 s** through the end of the summary step.

| Stage | API calls | Input tokens | Output tokens | Total tokens |
| --- | --- | --- | --- | --- |
| Diagnosis | 103 | 299,125 | 15,046 | 314,171 |
| Embedding | 33 | 143 | 0 | 143 |
| Summary | 1 | 1,149 | 203 | 1,352 |
| Total | 137 | 300,417 | 15,249 | 315,666 |

Token counts come from the API responses. Calls are recorded at the SDK level. HTTP retries inside the SDK are included in elapsed time.
