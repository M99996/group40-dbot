# Knowledge index preparation

These ten build artifacts were previously loose in the results root. They
describe two knowledge-index setups, not ten diagnoses. Organization made no
embedding or diagnostic model requests.

| Step | Contents |
| --- | --- |
| [01_ada_adapted/](01_ada_adapted/) | Earlier Ada restoration: 615 chunks across nine expert collections |
| [02_upstream_restored/](02_upstream_restored/) | Restored upstream loader/splitter: 1,527 chunks across nine collections |
| [03_analysis/结果分析.txt](03_analysis/结果分析.txt) | Purpose, procedure, results, and limitations in Chinese |
| [relocation.json](relocation.json) | Original/current paths and hashes |
| [03_analysis/organization-checks-20261127.json](03_analysis/organization-checks-20261127.json) | File integrity, reader paths, document links, and offline verification |

Each build has corpus, status, public-source proof, embedding-call, and log
files. The corpus stores text and metadata; actual Chroma vector stores remain
under .runtime/. Current diagnoses read the upstream corpus here. The earlier
Ada corpus remains the fallback for the legacy audit setup.

The [knowledge build scripts](../../experiments/knowledge_index/) and five-case
workflow use the shared paths in experiments/result_paths.py.
Reorganizing these files does not rebuild the indexes.
