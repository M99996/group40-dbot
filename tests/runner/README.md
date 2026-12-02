# Running tests

`run_test.py` takes a JSON specification and creates one results folder per
invocation. Supply the observations and reference labels for the cases you
intend to test. Use a unique case ID for each condition when comparing the
same case with different observations.

## Set up a live run

Run the commands from the repository root. Set `OPENAI_API_KEY` in your
local `.env` file, using `.env.example` as a starting point. Start Docker and
build the pinned runner image if needed.

```powershell
docker compose -f tests/runner/compose.yaml build runner
```

The runner copies the existing local Ada knowledge index for each batch.
If you need to create the index in a fresh checkout, run this one-time
setup command. It uses the embedding API and saves the index in `.runtime/`.

```powershell
docker compose --env-file .env -f tests/runner/compose.yaml run --rm runner python -B tests/runner/prepare_knowledge.py
```

## Write a specification

The following template illustrates the required fields. Replace the name,
purpose, and input path with those for your own run.

```json
{
  "name": "my-test",
  "purpose": "What question should this run answer?",
  "kind": "diagnosis",
  "cases": [
    {
      "id": "case-a",
      "input": "path/to/recorded_case.json",
      "condition": "Condition A"
    }
  ]
}
```

- The recorded case must contain `start_time`, `end_time`, and an
  `exceptions` object with the recorded metrics.
- Use `condition` to label cases in the output table. The chosen input
  files determine the observations D-Bot receives.
- Use `reference_labels` to provide your own array of reference labels.
  By default the runner reads `labels` from the case file. An empty
  array is the reference for a normal case. A case with no labels stays
  unscored. D-Bot receives a filtered evidence file with reference
  labels and any answer fields removed.
- Set `dbpa_metrics` to `true` on a case that uses the archived DBPA
  metric names. All paths in the specification are relative to the
  repository root.
- `timeout_seconds` defaults to 1800 per case or check.

Save your specification somewhere accessible from the runner and supply its
path to the CLI.

```powershell
docker compose --env-file .env -f tests/runner/compose.yaml run --rm runner python -B tests/runner/run_test.py --spec path/to/my-test.json
```

For local Python checks, use `"kind": "check"` and a `checks` array in place
of `cases`. Each check has an `id` and an `args` array containing
arguments for Python, such as `["-m", "pytest", "path/to/local_checks.py"]`.
Use a trusted specification and local checks. The tool records the exit
status and console output and writes its own summary.

```powershell
python -B tests/runner/run_test.py --spec path/to/my-checks.json
```

## Prepared diagnosis suites

| Specification | Windows launcher | Cases | Input source |
| --- | --- | ---: | --- |
| [db-gpt-original.json](../specs/db-gpt-original.json) | [db-gpt-original.cmd](../launchers/db-gpt-original.cmd) | 5 | Built-in DB-GPT cases 1 through 5 |
| [dbpa-24.json](../specs/dbpa-24.json) | [dbpa-24.cmd](../launchers/dbpa-24.cmd) | 24 | The six groups of four historical DBPA windows selected for the archived final-02 run |
| [sql-full-evidence.json](../specs/sql-full-evidence.json) | [sql-full-evidence.cmd](../launchers/sql-full-evidence.cmd) | 2 | The controlled missing-index case `sql-01-b` and excessive-index case `sql-03-b` with recorded SQL, plans, index inventories, and workload comparisons |

After completing setup and starting Docker Desktop, double-click the chosen
Windows launcher in File Explorer. Each launcher calls the same
`run_test.py --spec` entry point and keeps its window open at the end.
The specification filename, its `name` field, and its results directory use
the same name. The specs reference the existing inputs. The runner stages
the recorded evidence in each case's run folder, scores supplied labels, and
applies Trace Review. In the DBPA suite, normal cases have an empty reference
set and high-CPU cases are unscored for root-cause labels.

## Include process evaluation in a diagnosis

Choose `Y` at the Windows launcher's process review prompt to include the
Luna blind reviewer in the same run. This sends the suite's case evidence
packets to the configured OpenAI API. Choose `N` for diagnosis, label
comparison, and Trace Review. The launchers also accept the explicit
`--process-review` and `--diagnosis-only` options.

For a direct runner invocation, add `--process-review` to the diagnosis
command.

```powershell
docker compose --env-file .env -f tests/runner/compose.yaml run --rm runner python -B tests/runner/run_test.py --spec tests/specs/db-gpt-original.json --process-review
```

The runner first saves the diagnosis, label comparison, Trace Review, and
diagnosis usage. Process evaluation then uses the saved evidence and the
[process review rubric](process-review-rubric.md). The updated report
includes evidence-supported causes, how the reviewer rated explicit empty
predictions, HEval-style scores where reference causes exist, and a separate
process review cost row. The mean HEval-style score uses cases with complete
evidence reviews. Per-cause results show any provisional scores separately.

If a process review fails or is interrupted, resume the same saved run.
The runner uses the saved review protocol, reuses validated verdicts, and
tries to recover saved replies with a formatting error before making another
reviewer request. It then updates the same analysis and cumulative usage totals.

```powershell
docker compose --env-file .env -f tests/runner/compose.yaml run --rm --no-deps --pull never runner python -B tests/runner/run_test.py --resume-process-review path/to/saved/run
```

## Read the results

Look in `tests/results/<name>/<UTC run ID>/`.

| File or directory | What it contains |
| --- | --- |
| `analysis.md` | Results table, optional process evaluation, summary, and measured usage |
| `protocol.json` | Test specification and requested model settings |
| `run.json` | Run status, per-case results, input hashes, elapsed time, and usage |
| `private/` | Console logs, filtered inputs, diagnoses, API traces, and charts when available |
| `private/<case-id>/trace-review.json` | Per-case review of the saved diagnosis trace |
| `private/process_review/` | Blind packets, review protocol, and verdicts with evidence citations for an enabled process evaluation |

The CLI writes an analysis for completed, partial, and failed runs once their
result directory exists. GPT-6 Luna writes the live summary from recorded
results and selected report excerpts. The tool writes a short factual
summary if Luna is unavailable. Its result tables and timings are computed
directly from the run. The label comparison measures agreement with reference
labels. Evidence quality needs a separate assessment.

Wall time includes preparation and all recorded run stages. The cost
table includes tokens and calls for the diagnostic model, Ada retrieval
embeddings, Luna's summary, and process review when enabled. Counts come from the API responses, and
missing usage is shown as unavailable or unreported. Call counts are at the
SDK level. Retries within an SDK call contribute to its elapsed time.
One-time knowledge index preparation is tracked in its own local setup
logs.

## Review a diagnosis trace

The runner applies the same offline Trace Review to each attempted diagnosis.
It checks the saved input hash when one is supplied, the assigned and responding
experts, the requested and dispatched metrics, and whether the recorded metric
observations reached the reporter. SQL plans and index inventories in model
requests are compared with the saved input. Retrieval counts come from the
search log.

The report and `run.json` show the review status and link to the case's JSON
record. `verified` means the recorded checks passed. `incomplete` marks missing
or unreadable evidence. `mismatch` marks a discrepancy that the trace supports.
These apply to the recorded process. Label agreement and causal evidence
assessment are scored separately.

To inspect a saved diagnosis folder, including one from the archive, use
the read-only command below. It prints JSON and uses no API calls. The exit
codes are 0 for `verified`, 1 for `mismatch`, and 2 for `incomplete`.

```powershell
python -B tests/runner/trace_review.py --case-dir path/to/saved/case
```

## Prepare a process review

Use the [process review rubric](process-review-rubric.md) to assess causal
support and explicit abstentions. The preparation command reads saved diagnosis
runs and shows the number of cases ready for each type of review.

```powershell
python -B tests/runner/review_process.py --run-dir path/to/saved/run
```

Add `--write` to save the review inputs under each run's
`private/process_review/` directory. The command accepts multiple run
directories after `--run-dir`.

| File | Contents |
| --- | --- |
| `review_packets.json` | Blinded case packets with opaque IDs, emitted labels, final analysis, and observations with source pointers. The per-cause packets use the archived reviewer's fields. |
| `review_index.json` | Local case mapping, packet checksum, rubric version, and any missing-artifact issues. |

The packets include source measurements, structured tool returns, and the
availability of structured evidence at each diagnostic stage. Source pointers
are relative to the case folder in the local index. Give a reviewer the rubric
and one packet at a time. Keep the index and the reference labels in
`run.json` for local aggregation. Preparation runs offline.

## Run and resume a process review

Create the review batch with all prepared run directories and select cases by
suite and case ID. The reviewer runs in the project runner with the repo's API
configuration. Use a shell where `OPENAI_API_KEY` comes from the project
`.env` file.

```powershell
docker compose --env-file .env -f tests/runner/compose.yaml run --rm --no-deps --pull never runner python -B tests/runner/grade_process.py --batch review-01 --run-dir path/to/run --case suite/case-a
```

The batch records its prepared input checksums, rubric, and reviewer settings
in `tests/results/process_review/<batch>/protocol.json`. Completed verdicts
are saved in the batch's `private/` directory. Repeat `--case` to select
several cases. Resume with the same batch name and no case selection to
review all pending cases using the saved protocol.

Use `--prepare-only` with local Python to write the protocol and check the
selection offline. Use the same `DBOT_REASONING_EFFORT` value for the live
review.

Pass `--revision` when changes to the reviewer require a fresh protocol in
the same batch. Specify the prepared run directories when initializing the
revision. Resume with the same batch and revision to append verdicts under
its fixed protocol. For an abstention review, the runner groups metrics that
are absent from audited structured evidence. The reviewer assesses the
materiality of each group and cites the relevant metrics. The runner
validates coverage and computes the verdict from the structured assessment.
