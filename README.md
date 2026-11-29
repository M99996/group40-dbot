# Group 40 — D-Bot

Reproduction of the native D-Bot pipeline from `TsinghuaDatabaseGroup/DB-GPT`,
based on upstream commit `73cb3297fae0823c4bf8c3451513f7dbd3961f4b`.
The initial experiment replays a bundled case with recorded metrics.

## Setup

Run commands from the repository root in PowerShell:

```powershell
if (-not (Test-Path .env)) { Copy-Item .env.example .env }
```

Edit `.env` locally with an API key that permits model inference. The runner
loads this file with priority over inherited environment variables. Never commit
credentials. The paper's `gpt-4-0613` model was rejected as deprecated during
preflight; the requested `gpt-6-luna` is the configured adaptation target.
Chat Completions uses `reasoning_effort=none`. Agent sampling settings are restored
to upstream defaults: 0.7 for ChiefDBA and solvers, and 0 for role assignment.

```powershell
docker desktop start
docker compose -f experiments/compose.yaml build runner
docker compose -f experiments/compose.yaml up -d postgres
docker compose -f experiments/compose.yaml run --rm runner python experiments/environment_checks/preflight.py --check-api
```

The digest-pinned image uses Python 3.10.16, CPU-only PyTorch 2.1.0, and a complete
dependency lock. PostgreSQL 12.5 is available locally at `127.0.0.1:15432`.
Model credentials are supplied at runtime and never included in the image.
For desktop pgAdmin connection steps, see [the pgAdmin setup guide](docs/pgadmin-setup.txt).

## Verify and initialize

```powershell
docker compose -f experiments/compose.yaml run --rm runner python -m pytest experiments/standalone_runs/test_reproduction.py experiments/cpu_metric_verification/03_verify/test_metric_capture.py -q
Expand-Archive -LiteralPath experiments/knowledge_index/fixtures/upstream-public-reference.zip -DestinationPath .runtime/public-upstream -Force

docker compose -f experiments/compose.yaml run --rm runner python experiments/knowledge_index/02_upstream_restored/build_upstream_index.py
docker compose -f experiments/compose.yaml run --rm runner python experiments/run_case.py --check-only --status-file /workspace/results/environment_checks/runtime-status.json
```

Knowledge retrieval now defaults to the upstream `text-embedding-ada-002` model.
The first initialization calls the embedding API and requires embedding access.
The restored runtime uses `.runtime/DB-GPT-upstream/chroma_db`; earlier stores remain intact.
The upstream splitter configuration takes its native fallback path and currently creates
1,527 chunks in 9 collections, with the original 0.4 tool threshold.
Runtime checks process real recorded metrics, generate a chart, and construct
native agents. They do not generate LLM responses.

## Run the first live diagnosis

After API preflight succeeds and the knowledge index is initialized:

```powershell
docker compose -f experiments/compose.yaml run --rm runner python experiments/run_case.py --status-file /workspace/results/standalone_runs/latest-status.json
```

The default source case is `test_cases/testing_cases_2.json`. The runner writes
an evidence-only `input.json` with the recorded time window, alerts, metrics,
workload, and slow queries. Reference labels, top-level case descriptions, and
injection metadata are excluded from this copy. Native `run_diagnose.py`
executes in `.runtime/DB-GPT-upstream` and receives the filtered file.
The agent configuration matches upstream except for the authorized Luna replacement.

Each run saves a manifest with both input hashes, the filtered input, and a console log under
`results/private/<run-id>/`. Successful live runs also save the diagnosis in Markdown and JSON and
actual model responses with usage. `results/standalone_runs/latest-status.json` reports a new
run when using the command above. The three historical case-2 runs are grouped in
[the case-2 experiment](results/case_2_reproduction/README.md).
SDK timeouts and retries use upstream defaults; custom response
and diagnosis limits and embedding-response caching have been removed. Permanent
API configuration errors still stop immediately as a retained repair.

See [environment and configuration](docs/environment.md) for tool versions,
runtime settings, retained repairs, and file locations.
This recorded-case replay does not yet inject a live anomaly or reproduce the
paper's model-dependent numerical results.

Retrieval observations and embedding usage are saved with each run.
Use the [experiment scripts guide](experiments/README.md) to match scripts to the
[results guide](results/README.md).

## CPU metric capture

The [CPU capture script](experiments/cpu_metric_verification/02_capture/collect_live_cpu_case.py)
saves CPU observations with timestamps and units using the
[isolated Compose stack](experiments/cpu_metric_verification/01_prepare/compose.yaml).
Required CPU observations are retained even when not selected as anomalous.
The original recorded sample reports missing data explicitly.

## Stop the database

```powershell
docker compose -f experiments/compose.yaml stop postgres
```

This preserves database and model-cache volumes.
