# sql-full-evidence

## Test purpose

Evaluate D-Bot on the controlled missing-index and excessive-index cases with recorded SQL, execution plans, index inventories, and matched workload measurements.

## Results

Run status **completed**.

| Item | Condition | Status | Predicted labels | Reference labels | Label match | Searches with hits | Trace review | Seconds | Details |
| --- | --- | --- | --- | --- | --- | --- | --- | --- | --- |
| sql-01-b | Missing indexes with full SQL evidence | completed | missing indexes | missing indexes | match | 21/21 | verified | 198.264 | [Diagnosis](private/sql-01-b/diagnosis.md) [Log](private/sql-01-b/console.log) [Trace review](private/sql-01-b/trace-review.json) |
| sql-03-b | Too many indexes with full SQL evidence | completed | too many indexes | too many indexes | match | 18/18 | verified | 244.171 | [Diagnosis](private/sql-03-b/diagnosis.md) [Log](private/sql-03-b/console.log) [Trace review](private/sql-03-b/trace-review.json) |

Label matches compare normalized sets of labels. Trace review checks the saved tool and evidence records.

## Process evaluation

Review status **completed**. Recorded verdicts **2/2**.

[Reviewer protocol](private/process_review/protocol.json)

Evidence supported **2/2** emitted causes. Review coverage was **2/2**. All emitted causes were supported in **2/2** cases with emitted labels.

Mean HEval-style score **1.000** over **2** cases with reference causes and complete evidence reviews.

| Item | Assessment | Supported / Emitted causes | HEval-style | Details |
| --- | --- | --- | --- | --- |
| sql-01-b | root causes reviewed | 1/1 | 1.000 | [Verdict](private/process_review/verdicts/5d8eac641e1d.json) |
| sql-03-b | root causes reviewed | 1/1 | 1.000 | [Verdict](private/process_review/verdicts/8a4253d3e24b.json) |

## Summary

Both D-Bot cases completed, and both predicted labels matched the reference labels. Those matches alone do not verify how the diagnoses were reached.

For the missing-index case, the report found that the query used a sequential scan over 120,000 rows and that the observed schema’s index inventory had no entries. The recorded controls used an index scan and had much lower matched median latency. The report said CPU impact could not be assessed because there was no usable CPU time series; the cumulative row-returned counter lacked the timing and workload context needed to attribute it to this query.

For the excessive-index case, the report found eight B-tree indexes on the updated column, alongside higher latency and WAL per statement than in the controls. It treated redundant index maintenance as the strongest supported explanation for the added write overhead and a plausible contributor to latency, not as a proven cause of the entire increase.

Summary source `gpt-6-luna`.

## Cost

Wall time **554.989 s** for the recorded run stages.

| Stage | API calls | Input tokens | Output tokens | Total tokens |
| --- | --- | --- | --- | --- |
| Diagnosis | 105 | 320,533 | 15,898 | 336,431 |
| Embedding | 39 | 169 | 0 | 169 |
| Summary | 1 | 1,141 | 180 | 1,321 |
| Process review | 2 | 10,731 | 223 | 10,954 |
| Total | 147 | 332,574 | 16,301 | 348,875 |

Token counts come from the API responses. Calls are recorded at the SDK level. HTTP retries inside the SDK are included in elapsed time.
