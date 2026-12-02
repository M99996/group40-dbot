# Read-only SQL and index evidence retest

GPT-6 Luna completed three full D-Bot diagnoses. The run used the saved Ada index and the 0.4 retrieval distance threshold. Case 5 replayed its recorded slow SQL and alert. The two DBPA windows retained their recorded metrics, empty workload and slow-SQL fields, and empty alerts. The staged inputs matched the bytes actually used in the earlier runs. Reference labels remained outside model inputs.
[Run protocol](protocol.json) · [Case and trace summary](summary.json)

## Three full diagnoses

| Case | Recorded slow SQL seen by Luna | Index-advisor calls | Reference labels | Previous → current label |
| --- | ---: | ---: | --- | --- |
| [testing_cases_5](cases/testing_cases_5/diagnosis.md) · [trace](../../private/20261130T192112947679Z/api_calls.jsonl) | 1/1 | 5 | `cpu contention`, `poor join performance` | `None` → `None` |
| [dbpa-32-128-001696](cases/dbpa-32-128-001696/diagnosis.md) · [trace](../../private/20261130T192113315438Z/api_calls.jsonl) | 0/0 | 1 | `missing indexes` | `None` → `None` |
| [dbpa-32-128-003155](cases/dbpa-32-128-003155/diagnosis.md) · [trace](../../private/20261130T192113295424Z/api_calls.jsonl) | 0/0 | 5 | `too many indexes` | `None` → `None` |

All three expert traces and final report requests carried `missing_data` for execution plans and the existing-index inventory. The logs recorded 11 advisor dispatches, and each case included its explicit missing-workload-statistics response. Both DBPA expert traces also described the absent SQL workload and slow SQL. All three reports stated that the plans and index inventory were missing. Exact label-set agreement was 0/3.

Case 5 delivered the original slow SQL to Luna at expert request 6. Its five live slow-query knowledge lookups all returned hits. The separate offline test forced zero hits and confirmed that the SQL text still reached the observation. Case 5 had a workload query count and a slow statement, while the advisor lacked the separate per-database SQL template statistics it needs. The final report treated the query as a plausible contributor and left CPU saturation, the join strategy, and specific index causes unconfirmed.
[Case 5 report](cases/testing_cases_5/diagnosis.md) · [Offline regression output](validation/offline-tests.log)

## Read-only PostgreSQL 12.5 positive check

The separate lab check used a verified read-only transaction and a trusted catalog SELECT. `EXPLAIN (FORMAT JSON)` returned an estimated `Index Scan` on `pg_class_oid_index`. The collector recorded three indexes on `pg_class`, with 117 entries in the inspected `pg_catalog` inventory. The inventory matched before and after collection. This check exercised the available-evidence branch with genuine locally collected data. The three historical diagnoses used their own recorded evidence.
[Read-only plan and catalog proof](validation/read-only-probe.json) · [Snapshot and replay code](../../../third_party/DB-GPT/multiagents/tools/database_evidence.py)

## Index-advisor behavior

The diagnosis entry point accepts recorded workload statistics when provided. The advisor returns a distinct `missing_data` response when those statistics are absent. The diagnosis path uses a read-only connection and hypothetical indexes, and algorithm initialization has no catalog-wide index deletion. Plan and catalog snapshots are independently available through the evidence reader.

The lab server had no HypoPG installation. The populated advisor path was verified with a mocked connector in the offline suite. The live read-only check covered plan and index inventory collection, and the three Luna runs covered the advisor's missing-data response.
[Advisor code](../../../third_party/DB-GPT/multiagents/tools/index_advisor/api.py) · [Algorithm initialization](../../../third_party/DB-GPT/multiagents/tools/index_advisor/index_selection/selection_algorithms/selection_algorithm.py)
