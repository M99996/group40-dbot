# Case 2 reproduction: three historical diagnoses

This experiment groups the three completed diagnoses of the upstream case
testing_cases_2. The records were reorganized on 2026-11-27; no diagnosis or
embedding API was called during organization.

Start with [the Chinese result analysis](03_analysis/结果分析.txt). It explains
the purpose, procedure, results, interpretation, and evidence limitations.

## Read in experiment order

| Step | Contents |
| --- | --- |
| [01_prepare/](01_prepare/) | Environment/build records, component checks, model-access checks, restoration audits, and six local failed/check-only/API-blocked attempts |
| [02_runs/01_mpnet/](02_runs/01_mpnet/) | First complete diagnosis with the earlier MPNet knowledge setup |
| [02_runs/02_ada/](02_runs/02_ada/) | Intermediate Ada diagnosis using the same sanitized input as the first run |
| [02_runs/03_upstream_restored/](02_runs/03_upstream_restored/) | Restored upstream setup with Ada and a byte-for-byte copy of the original case |
| [03_analysis/](03_analysis/) | Diagnosis comparison, retrieval investigations, embedding comparison, extra-label trace, and the Chinese explanation |
| [04_checkpoint/manifest.json](04_checkpoint/manifest.json) | November 14 checkpoint metadata; report paths now point to their corresponding run folders |
| [04_checkpoint/organization-checks-20261127.json](04_checkpoint/organization-checks-20261127.json) | Organization verification: file integrity, ignored private records, links, and the scope of offline checks |
| [relocation.json](relocation.json) | Original/current paths and file hashes for all 78 moved artifacts |

## The three completed runs

| Run | Run ID | Report | Status | Labels |
| --- | --- | --- | --- | --- |
| First MPNet | 20261105T201559128404Z | [diagnosis.md](02_runs/01_mpnet/diagnosis.md) | [status.json](02_runs/01_mpnet/status.json) | highly deletes |
| Intermediate Ada | 20261113T065744957684Z | [diagnosis.md](02_runs/02_ada/diagnosis.md) | [status.json](02_runs/02_ada/status.json) | highly deletes; CPU CONTENTION |
| Restored upstream setup | 20261113T073708312842Z | [diagnosis.md](02_runs/03_upstream_restored/diagnosis.md) | [status.json](02_runs/03_upstream_restored/status.json) | highly deletes; CPU CONTENTION |

The reference label is highly deletes. These are three executions of one case
under evolving settings, not three independent cases or a completed five-case
evaluation. The first two runs used sanitized input; the third used the original
bytes. Simple label agreement does not establish causal or evidence correctness.

Each run folder has a human-readable report and a status snapshot. The restored
run also has [summary.json](02_runs/03_upstream_restored/summary.json).
Its private/ subdirectory contains the full original input, manifest, report
records, model responses, and logs. All private/ subdirectories in this
experiment are excluded from Git and may be absent in a downloaded checkout.
The public report copies retain the original report bytes.

## Related records outside this experiment

The [case-2 comparison and audit scripts](../../experiments/case_2_reproduction/03_analysis/)
are in the matching experiment directory. The
[public reference archive](../../experiments/knowledge_index/fixtures/upstream-public-reference.zip)
is under knowledge_index; the checkpoint manifest retains its original path.

The shared Ada/upstream corpus, status, proof, and usage records are grouped in
[knowledge_index](../knowledge_index/README.md). Current scripts and this
historical experiment use them. The vector store remains under .runtime/.

[CPU capture](../cpu_metric_verification/README.md) is a separate measurement exercise.
[The five-case audit](../archive/offline-audit-20261126/) and
[the five-case workflow](../../experiments/five_case_baseline/README.txt)
also remain separate. Existing historical runs are not silently reused as fresh
five-case baseline runs.

Original inputs, private logs, manifests, and report contents were preserved.
Path fields in public summaries/checkpoint records were updated; relocation.json
records before/after hashes and identifies those metadata-only updates.
Old paths inside original logs remain historical observations.
