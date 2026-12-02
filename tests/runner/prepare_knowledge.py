"""Initialize the local Ada knowledge index for a new checkout."""

import os
from pathlib import Path
import subprocess
import sys
from tempfile import TemporaryDirectory
from zipfile import ZipFile

from diagnosis import HERE, configure_environment
from paths import KNOWLEDGE, LOCAL, OLD_EXPERIMENTS

PUBLIC_FILES = (
    "configuration.json", "cpu.json", "disk.json", "index.json", "write.json",
    "memory.json", "query.json", "recovery.json", "workload.json", "testing_cases_2.json",
)


def main():
    if (KNOWLEDGE / "upstream-index-status.json").is_file():
        print("The local knowledge index is already prepared.")
        return 0
    env = configure_environment()
    archive = OLD_EXPERIMENTS / "knowledge_index/fixtures/upstream-public-reference.zip"
    public = LOCAL / "public-upstream"
    public.mkdir(parents=True, exist_ok=True)
    with ZipFile(archive) as bundle:
        for name in PUBLIC_FILES:
            path = public / name
            if not path.exists():
                with path.open("xb") as stream:
                    stream.write(bundle.read(name))
    KNOWLEDGE.parent.mkdir(parents=True, exist_ok=True)
    with TemporaryDirectory(prefix="knowledge-", dir=KNOWLEDGE.parent) as working:
        target = Path(working) / "index"
        env.update(DBOT_KNOWLEDGE_BUILD=str(target), DBOT_USAGE_LOG=str(target / "usage.jsonl"))
        result = subprocess.run([sys.executable, "-B", str(HERE / "run_native.py")],
                                cwd=HERE, env=env)
        if result.returncode:
            log = target / "upstream-index-build.log"
            if log.is_file():
                print(log.read_text(encoding="utf-8"), file=sys.stderr)
            return result.returncode
        target.rename(KNOWLEDGE)
    print("Knowledge index:", KNOWLEDGE)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
