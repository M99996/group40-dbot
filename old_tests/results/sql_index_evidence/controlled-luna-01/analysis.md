# Controlled index reproduction on PostgreSQL 12.5

Two new cases use the query shapes recovered from the DBPA workload generators. Each case has a control-before window, an observed window, and a control-after window. The dedicated PostgreSQL 12.5 container used an internal Docker network, one CPU, and temporary storage. Fresh tables have the same generated contents and matched parameter sequences. No alerts were recorded. Every window uses one client, one statement per transaction, `synchronous_commit = off`, and no parallel query workers. Each `UPDATE` window uses the same PostgreSQL random seed. The two case recordings are separate from the original DBPA data.
[Capture protocol](protocol.json) · [Capture code](../../../experiments/sql_index_evidence/01_capture_index_cases.py) · [SQL template provenance](../../../plan/dbpa-sql-reference.md)

## Measured evidence

| Case | Window | Existing indexes | Access node | Median client ms | P95 client ms | WAL bytes per statement | Primary records |
| --- | --- | ---: | --- | ---: | ---: | ---: | --- |
| Missing index | Control before | 1 | `Index Scan` | 0.171 | 0.268 | 0.00 | [plan and inventory](lookup-01/control_before/capture.json) · [SQL log](lookup-01/control_before/executed-sql.jsonl) |
| Missing index | Observed | 0 | `Seq Scan` | 11.009 | 11.898 | 0.00 | [plan and inventory](lookup-01/observed/capture.json) · [SQL log](lookup-01/observed/executed-sql.jsonl) |
| Missing index | Control after | 1 | `Index Scan` | 0.182 | 0.252 | 0.00 | [plan and inventory](lookup-01/control_after/capture.json) · [SQL log](lookup-01/control_after/executed-sql.jsonl) |
| Excessive indexes | Control before | 1 | `Index Scan` | 0.213 | 0.304 | 200.27 | [plan and inventory](update-01/control_before/capture.json) · [SQL log](update-01/control_before/executed-sql.jsonl) |
| Excessive indexes | Observed | 17 | `Index Scan` | 0.367 | 0.584 | 2396.47 | [plan and inventory](update-01/observed/capture.json) · [SQL log](update-01/observed/executed-sql.jsonl) |
| Excessive indexes | Control after | 1 | `Index Scan` | 0.211 | 0.307 | 200.27 | [plan and inventory](update-01/control_after/capture.json) · [SQL log](update-01/control_after/executed-sql.jsonl) |

The lookup used a table with 240,000 rows. It returned exactly one row in each measured execution. In the observed window, the `Seq Scan` returned one row and removed **239,999** rows by filter. Both control plans used `i_id`. The observed median was **62.4×** the mean of the two control medians.
[Observed lookup plan](lookup-01/observed/capture.json)

The update case used a 60,000-row table and updated `name0` for one row per statement. The observed table had **16 same-definition secondary indexes on the updated column** in addition to the `i_id` index. The access node used `i_id` in all three windows. The observed median client latency was **1.73×** the mean of the control medians, and the mean WAL bytes per statement were **11.97×** the mean of the controls. This fixture isolates index maintenance under a write workload by deliberately using duplicate indexes.
[Observed update plan and catalog](update-01/observed/capture.json)

The lookup probe executed `SELECT * FROM aa WHERE id = 213757`. The update probe executed `UPDATE aa SET name0 = repeat(round(random() * 999)::text, 24) WHERE id = 34673`. Each SQL log retains the executed parameter values for warmups, measured statements, and the plan probe. The reported client latency and WAL measurements exclude warmups and plan probes. WAL is the change in the isolated cluster's insert LSN divided by the number of measured operations. The index inventories were collected in read-only transactions and matched across the beginning and end of each window. The `plan` in each capture contains the actual `EXPLAIN (ANALYZE, BUFFERS, FORMAT JSON)` output. The separate `catalog` contains the read-only index inventory.

## Luna diagnosis and evidence review

GPT-6 Luna completed one full D-Bot diagnosis per case using the saved measurements. The case inputs excluded the reference labels. The traces verify that the current and control plans, observed catalog, and measured comparisons reached the experts and the final reporter. The label records came from the separate final label responses. The two cases yielded **2/2** exact label-set matches and **2/2** evidence-supported reference labels in one manual review using the project rubric. Review coverage was 2/2 emitted labels and each case earned an HEval-style score of 1.00.
[Trace summary](summary.json) · [Evidence rubric](../../process_evaluation/01_root_cause_rubric.md)

| Case | Expert team in priority order | Luna label | Exact match | Evidence review |
| --- | --- | --- | --- | --- |
| [lookup-01](lookup-01/diagnosis.md) | `QueryExpert`, `WorkloadExpert`, `IndexExpert` | `["missing indexes"]` | Yes | Supported |
| [update-01](update-01/diagnosis.md) | `QueryExpert`, `WorkloadExpert`, `IndexExpert` | `["too many indexes"]` | Yes | Supported |

### Missing index

Luna tied `missing indexes` to the recorded `id` equality predicate. The Index Expert compared the observed sequential scan with the two `i_id` scans, and the final report connected the 239,999 rejected rows, the empty observed index catalog, and the latency difference. The final report treated the control index definitions as unverified even though they were supplied in the workload comparison. Both control captures independently record `i_id` as a B-tree on `id`. CPU data was unavailable and the report left CPU attribution open.
[Final diagnosis](lookup-01/diagnosis.md) · [Raw Luna trace](../../private/20261130T194945791380Z/api_calls.jsonl)

### Excessive indexes

Luna followed the `UPDATE` from the `i_id` scan to the write on `name0`. The Index Expert identified the 16 duplicate indexes on that column. The final report linked those indexes to the higher WAL per statement, higher latency, and more shared-buffer hits while row access stayed an indexed single-row lookup. This supports additional index maintenance as the strongest explanation for the measured regression. The report limited the conclusion to the supplied evidence.
[Final diagnosis](update-01/diagnosis.md) · [Raw Luna trace](../../private/20261130T194945791816Z/api_calls.jsonl)

The index adviser returned `missing_data` in both runs because it requires separate workload statistics with SQL templates. The experts used the recorded SQL, execution plans, and index catalog to make their diagnoses.

The evidence review covers one controlled run per fault.
