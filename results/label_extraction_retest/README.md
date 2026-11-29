# Label extraction retest

The [label-prompt-01 analysis](label-prompt-01/analysis.md) covers the change
from extracting causes mentioned in a report to selecting causes the report
supports. Its main artifacts are in the same batch directory.

| File | Contents |
| --- | --- |
| [prompt_diff.md](label-prompt-01/prompt_diff.md) | Old and revised reporter instructions with the report body represented by a placeholder |
| [protocol.json](label-prompt-01/protocol.json) | Input provenance, fingerprints, allowed labels, model settings, and expected outputs |
| [02_replays.json](label-prompt-01/02_replays.json) | Responses and scores for the paired label requests and synthetic controls |
| [03_full_diagnoses.json](label-prompt-01/03_full_diagnoses.json) | Full-run summaries and pointers to the saved diagnostic traces |
| [03_full/](label-prompt-01/03_full/) | Status and runner output for the original Cases 2 and 5 |

The original and new full API logs live under `results/private/<run-id>/`.
[Reproduction commands](../../experiments/label_extraction_retest/README.md)
