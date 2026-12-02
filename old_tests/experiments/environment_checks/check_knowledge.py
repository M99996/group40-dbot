"""Verify native vector retrieval using actual bundled knowledge documents."""

import json
import sys
from pathlib import Path
if not __package__:
    sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from result_paths import ENVIRONMENT_RESULTS

sys.path.insert(0, str(Path.cwd()))
from server.knowledge_base.kb_doc_api import fetch_expert_kb_names, search_docs
from server.knowledge_base.kb_service.base import KBServiceFactory

experts = fetch_expert_kb_names()
counts = {}
for expert in experts:
    service = KBServiceFactory.get_service(expert, "chromadb")
    counts[expert] = service.chroma._collection.count()
    if not counts[expert]:
        raise RuntimeError("The knowledge collection is empty: " + expert)
cpu = KBServiceFactory.get_service("CpuExpert", "chromadb")
query = cpu.chroma.get(limit=1)["documents"][0]
documents = search_docs(query, knowledge_base_name="CpuExpert", top_k=2, score_threshold=0.4)
if not documents:
    raise RuntimeError("Native retrieval returned no documents for an indexed query.")
report = {"expert_count": len(experts), "collection_counts": counts,
          "retrieval_results": len(documents),
          "retrieved_causes": [doc.metadata.get("cause_name") for doc in documents],
          "llm_calls": 0}
path = ENVIRONMENT_RESULTS / "knowledge-check.json"
path.parent.mkdir(parents=True, exist_ok=True)
path.write_text(json.dumps(report, indent=2) + "\n", encoding="utf-8")
print(json.dumps(report, indent=2))
