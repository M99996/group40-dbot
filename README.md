# Group 40 — D-Bot

This project reproduces the D-Bot database diagnosis pipeline from
`TsinghuaDatabaseGroup/DB-GPT`, based on upstream commit
`73cb3297fae0823c4bf8c3451513f7dbd3961f4b`. The recorded-case experiments
provide database observations to D-Bot and save its diagnoses and traces.

| Directory | Contents |
| --- | --- |
| [tests/runner](tests/runner/README.md) | Active test runner, Docker configuration, and report generator |
| `tests/results/` | One folder per test and per run, with an automatically generated `analysis.md` |
| [old_tests](old_tests/README.md) | Previous experiment scripts and results, grouped by experiment |
| `third_party/DB-GPT/` | Vendored diagnosis code |
| `.runtime/` | Local runtime and knowledge index |

Use the [active test guide](tests/runner/README.md) to prepare the runtime,
supply a test specification, and read the outputs. The runner uses GPT-6 Luna
for diagnoses and writes the batch report after each run.

See the [pgAdmin setup guide](docs/pgadmin-setup.txt) for access to the local
PostgreSQL database at `127.0.0.1:15432`. The previous approach and its environment
details are in the [environment notes](docs/environment.md).
