"""Audit native Ada requests while retaining its original encoding and normalization."""

import ast
import hashlib
import json
import os
import time
from pathlib import Path
from result_paths import ADA_INDEX_RESULTS, ROOT

ADA = "text-embedding-ada-002"
EXPERT_FILES = {"ConfigurationExpert": "configuration", "CpuExpert": "cpu",
                "DiskExpert": "disk", "IndexExpert": "index", "IoExpert": "write",
                "MemoryExpert": "memory", "QueryExpert": "query",
                "RecoveryExpert": "recovery", "WorkloadExpert": "workload"}
CACHE = ROOT / ".runtime/embedding-cache/ada.json"
os.environ.setdefault("TIKTOKEN_CACHE_DIR", str(ROOT / ".runtime/tokenizer-cache"))


def write_json(path, value):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(value, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")


def digest(value):
    return hashlib.sha256(json.dumps(value, sort_keys=True, ensure_ascii=False).encode()).hexdigest()


def validate_public_corpus(corpus):
    proofs = []
    for expert, name in EXPERT_FILES.items():
        public = json.loads((ROOT / ".runtime/public-upstream" / f"{name}.json").read_text())
        source = json.loads((ROOT / "third_party/DB-GPT/knowledge_base" / expert /
                             "content" / f"{name}.json").read_text())
        assert source == public
        metrics = [row["metrics"] for row in public]
        assert all(any(text in item for item in metrics) for text in corpus[expert]["documents"])
        proofs.append({"expert": expert, "chunks": len(corpus[expert]["documents"]),
                       "public_metrics_sha256": digest(metrics), "public_source_equal": True})
    public_case = json.loads((ROOT / ".runtime/public-upstream/testing_cases_2.json").read_text())
    source_case = json.loads((ROOT / "third_party/DB-GPT/test_cases/testing_cases_2.json").read_text())
    assert public_case == source_case
    metric_names = {key for group in public_case["exceptions"].values() for key in group}
    metric_names.add("cpu_usage")
    return proofs, metric_names


def configured_metric_names():
    from prometheus_service_docker.metric_data import CPU_MODE_METRICS
    import yaml

    path = ROOT / "third_party/DB-GPT/prometheus_service_docker/prometheus_metrics.yaml"
    config = yaml.safe_load(path.read_text(encoding="utf-8"))
    names = {item["query"].split("{", 1)[0] for name, queries in config.items()
             if name.endswith("_metrics") for item in queries}
    if os.environ.get("DBOT_DBPA_EVALUATION") == "1":
        from dbpa_cpu_conversion.recorded_metrics import verified_dbpa_metric_names

        names.update(verified_dbpa_metric_names())
    return names | set(CPU_MODE_METRICS)


class AuditedAdaAPI:
    def __init__(self, resource, provider, corpus, journal):
        import tiktoken
        _, self.metric_names = validate_public_corpus(corpus)
        self.metric_names.update(configured_metric_names())
        self.encoding = tiktoken.encoding_for_model(ADA)
        self.allowed = {tuple(self.encoding.encode(text, allowed_special=provider.allowed_special,
                                                   disallowed_special=provider.disallowed_special))
                        for item in corpus.values() for text in item["documents"]}
        self.resource = resource
        self.journal = journal
        self.calls = json.loads(journal.read_text()) if journal.exists() else []
        self.cache_hits = 0

    def allowed_query(self, tokens):
        text = self.encoding.decode(tokens)
        if text in ("workload", "slow query"):
            return True
        try:
            names = ast.literal_eval(text)
        except (ValueError, SyntaxError):
            return False
        return isinstance(names, list) and all(isinstance(name, str) and name in self.metric_names
                                              for name in names)

    def create(self, **parameters):
        if parameters.get("model") != ADA:
            raise RuntimeError("The restored knowledge index requires Ada.")
        if not all(tuple(tokens) in self.allowed or self.allowed_query(tokens)
                   for tokens in parameters["input"]):
            raise RuntimeError("Embedding input is outside verified public metrics and native queries.")
        started = time.monotonic()
        response = self.resource.create(**parameters)
        payload = response.model_dump()
        if payload["model"] not in (ADA, ADA + "-v2"):
            raise RuntimeError("Unexpected embedding response model.")
        self.calls.append({"requested_model": ADA, "response_model": payload["model"],
                           "input_items": len(parameters["input"]), "usage": payload["usage"],
                           "request_id": getattr(response, "_request_id", None),
                           "seconds": round(time.monotonic() - started, 3)})
        write_json(self.journal, self.calls)
        return response


def install_audit(journal):
    import configs
    from server.utils import load_local_embeddings
    if configs.EMBEDDING_MODEL != ADA:
        return None
    corpus_path = Path(os.environ.get("DBOT_EMBEDDING_CORPUS", ADA_INDEX_RESULTS / "ada-index-corpus.json"))
    corpus = json.loads(corpus_path.read_text())
    provider = load_local_embeddings(model=ADA)
    if str(provider.client._client.base_url).rstrip("/") != "https://api.openai.com/v1":
        raise RuntimeError("Only the official OpenAI endpoint is permitted for this experiment.")
    resource = provider.client
    audited = AuditedAdaAPI(resource, provider, corpus, Path(journal))
    provider.client = audited
    return audited
