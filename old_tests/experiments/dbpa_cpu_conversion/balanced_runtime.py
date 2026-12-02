"""Run one DBPA case with a private native runtime and the frozen Ada index."""

from pathlib import Path
import os
import shutil
import tempfile

import yaml

from balanced_inputs import INDEX_DIRECTORIES, METRICS
from five_case_baseline import workflow as flow
import prepare_runtime
import run_case


def run():
    restored = (flow.ROOT / flow.existing_index()["directory"]).parent
    os.environ["DBOT_DBPA_EVALUATION"] = "1"
    with tempfile.TemporaryDirectory(prefix="dbpa-diagnosis-") as directory:
        prepare_runtime.RUNTIME = Path(directory)

        def prepare_with_recorded_metrics():
            runtime = prepare_runtime.prepare_runtime()
            for name in INDEX_DIRECTORIES:
                shutil.copytree(restored / name, runtime / name, dirs_exist_ok=True)
            config_path = runtime / "prometheus_service_docker/prometheus_metrics.yaml"
            config = yaml.safe_load(config_path.read_text(encoding="utf-8"))
            for group in ("cpu_metrics", "io_metrics", "memory_metrics"):
                queries = {item["query"] for item in config[group]}
                config[group].extend({"query": name, "instance_from": "node"}
                                     for name in METRICS if name not in queries)
            config_path.write_text(yaml.safe_dump(config, sort_keys=False), encoding="utf-8")
            return runtime

        run_case.prepare_runtime = prepare_with_recorded_metrics
        return run_case.main()


if __name__ == "__main__":
    raise SystemExit(run())
