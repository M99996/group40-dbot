# Environment and configuration

These notes describe the archived environment. References to `experiments/`
and `results/` follow the original layout documented in the
[archive guide](../old_tests/README.md). See the [active test guide](../tests/runner/README.md)
for the current runner and Docker commands.

Documentation updated: 2026-11-16. Runtime settings below describe the saved
baseline validated on 2026-11-13. Package versions come from the Docker build
and dependency lock; no new model requests are needed to read this document.

## Source and runtime files

| File or directory | Purpose |
| --- | --- |
| [upstream-version.txt](upstream-version.txt) | Upstream repository and fixed source commit |
| `third_party/DB-GPT/` | Vendored source with the retained compatibility and correctness repairs |
| `experiments/environment_checks/Dockerfile` | Isolated Python runner image |
| `experiments/environment_checks/requirements-reproduction.lock.txt` | Complete installed dependency lock |
| `experiments/compose.yaml` | Runner and PostgreSQL services |
| `.env.example` | Local API configuration template |
| `experiments/prepare_runtime.py` | Runtime generation and original-case preparation |
| `.runtime/DB-GPT-upstream/` | Generated working copy; excluded from Git |

## Software versions

| Component | Version or configuration |
| --- | --- |
| Host interface | Windows PowerShell with Docker Desktop using the Linux/WSL2 engine |
| Python | 3.10.16, Debian Bookworm image pinned by digest |
| PostgreSQL | 12.5, image pinned by digest |
| PyTorch | 2.1.0+cpu |
| LangChain | 0.0.344 |
| Pydantic | 1.10.13 |
| OpenAI SDK | 1.55.3 |
| HTTPX | 0.27.2 |
| Sentence Transformers | 2.7.0 |
| Transformers | 4.35.2 |
| Chroma | 0.4.20 |
| PostHog | 3.5.0 |
| SQLAlchemy | 2.0.19 |

The dependency lock is authoritative for all remaining packages. The runner
uses an API-only import path, so optional GPU inference backends are not loaded.
The original requirements contain version ranges and do not specify the
authors' complete installed environment.

## API and agent configuration

Copy `.env.example` to `.env` and configure it locally. The key needs access to
Chat Completions and embeddings. The runner loads `.env` with priority over
inherited environment variables; `.env` is excluded from Git.

| Setting | Current value |
| --- | --- |
| Diagnosis model | `gpt-6-luna` |
| Reasoning effort | `none` |
| Knowledge embedding model | `text-embedding-ada-002` |
| API base URL | `https://api.openai.com/v1` |
| ChiefDBA and solver temperature | 0.7 |
| Role-assignment temperature | 0 |
| Main agent output budget | 2,048 tokens |
| Role-assignment output budget | 256 tokens |
| Maximum conversation rounds | 3 |
| Device configuration | Upstream `auto`; installed PyTorch build is CPU-only |

Luna is the user-approved replacement for the unavailable original chat model.
The generated agent YAML otherwise retains the upstream settings. SDK timeout
and retry defaults apply, and the upstream application retry limit is 1,000.
Permanent API configuration errors fail immediately. No custom response limit,
whole-diagnosis timeout, or embedding-response cache is enabled by default.

## Knowledge configuration

| Setting | Value |
| --- | --- |
| Vector store | Chroma |
| Index directory | `.runtime/DB-GPT-upstream/chroma_db` |
| Configured splitter | `ChineseRecursiveTextSplitter` |
| Chunk size / overlap | 50 / 50 |
| Indexed JSON field | `metrics` |
| Vector handling | L2 normalization and squared L2 distance |
| Tool search threshold | Distance <= 0.4 |
| Tool result limit | 2 after root-cause deduplication |
| Global configuration threshold | 0.49; tool calls explicitly use 0.4 |

The upstream template does not provide a usable tokenizer for the configured
Chinese splitter with this online-model setup. The original loader therefore
takes its existing fallback path: character-based `RecursiveCharacterTextSplitter`
with size and overlap 50 / 50. The saved baseline contains 1,527 chunks in nine
expert collections. Descriptions and analysis steps remain metadata rather
than additional indexed text.

Index validation uses fixed public JSON references. After a clean checkout,
restore them before running `experiments/knowledge_index/02_upstream_restored/build_upstream_index.py`:

```powershell
Expand-Archive -LiteralPath experiments/knowledge_index/fixtures/upstream-public-reference.zip -DestinationPath .runtime/public-upstream -Force
```

Index construction makes real embedding API requests. See the root README for
build, validation, and diagnosis commands.

Build artifacts are grouped in `results/knowledge_index/`, with earlier Ada and
restored upstream records in separate numbered folders. Scripts read corpus and
status files there; the Chroma vector-store directory above is unchanged.
CPU capture and metric verification records are grouped in
`results/cpu_metric_verification/`.

## Database and inputs

The runner connects to `postgres:5432` on the Compose network. Desktop tools
connect to `127.0.0.1:15432`. The development database and user are `dbot`; the
local account settings are defined in `experiments/compose.yaml`. See
[pgadmin-setup.txt](pgadmin-setup.txt) for desktop connection steps.

The saved database check confirms only the `plpgsql` extension. Do not assume
that `pg_stat_statements`, `pg_hint_plan`, or HypoPG is installed or validated.

The default diagnosis source is
`third_party/DB-GPT/test_cases/testing_cases_2.json`. The runner projects the
recorded observations into a separate `input.json` and records both SHA-256
hashes in the run manifest. Alert annotations stay with the observations.
Top-level descriptions, reference labels, and injection metadata stay out of
the diagnostic file. The recorded-case replay analyzes saved observations
from the historical workload.

## Retained repairs and saved artifacts

Retained repairs cover API-only imports, missing local embedder fallback,
metric lookup and validation, explicit missing-data status, detector-result
unpacking, short-series sampling, chart generation, required CPU collection,
index clearing on rebuild, report timestamps, and Luna request compatibility.

Each complete diagnosis stores its input, report, model responses, and retrieval
log under `results/private/<run-id>/`. Public summaries are saved in `results/`.
New standalone runs default to `results/standalone_runs/latest-status.json`. Historical
case-2 evidence is grouped under `results/case_2_reproduction/`; see its README
for preparation records, the three diagnoses, and result analysis. Private API logs,
credentials, generated runtime files, and caches are excluded from Git.
