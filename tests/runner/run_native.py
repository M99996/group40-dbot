"""Launch the preserved audited diagnosis and meter the native SDK calls."""

from functools import partial, wraps
import os
from pathlib import Path
import runpy
import sys

from paths import OLD_EXPERIMENTS, ROOT
from diagnosis import prepare_runtime
from usage import record_call


def meter(resource, stage, journal):
    create = resource.create

    @wraps(create)
    def tracked(instance, *args, **kwargs):
        return record_call(journal, stage, kwargs.get("model"),
                           lambda: create(instance, *args, **kwargs))

    resource.create = tracked


def main():
    from openai.resources.chat.completions import Completions
    from openai.resources.embeddings import Embeddings

    journal = Path(os.environ["DBOT_USAGE_LOG"])
    meter(Completions, "diagnosis", journal)
    meter(Embeddings, "embedding", journal)
    sys.path.insert(0, str(OLD_EXPERIMENTS))

    import result_paths

    if destination := os.environ.get("DBOT_KNOWLEDGE_BUILD"):
        import prepare_runtime as archived_runtime

        target = Path(destination)
        target.mkdir()
        archived_runtime.prepare_runtime = partial(prepare_runtime, target / "runtime")
        result_paths.UPSTREAM_INDEX_RESULTS = target
        entry = OLD_EXPERIMENTS / "knowledge_index/02_upstream_restored/build_upstream_index.py"
    else:
        entry = OLD_EXPERIMENTS / "standalone_runs/run_diagnose_audited.py"

    # The audit reads the vendored source and public reference files from the current repository.
    result_paths.ROOT = ROOT
    runpy.run_path(str(entry), run_name="__main__")


if __name__ == "__main__":
    main()
