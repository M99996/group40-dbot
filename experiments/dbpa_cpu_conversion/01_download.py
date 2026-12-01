"""Download and fingerprint the pinned DBPA archive and author metadata."""

import argparse
from shutil import copyfileobj
from urllib.request import urlopen

from dbpa import ASSETS, batch_path, verify_asset, write_json


def download(name):
    source = batch_path(name) / "01_source"
    source.mkdir(parents=True, exist_ok=True)
    assets = {}
    for filename, (url, _, _) in ASSETS.items():
        path = source / filename
        if not path.exists():
            temporary = path.with_suffix(path.suffix + ".part")
            with temporary.open("xb") as stream:
                try:
                    with urlopen(url, timeout=60) as response:
                        copyfileobj(response, stream)
                except BaseException:
                    stream.close()
                    temporary.unlink()
                    raise
            try:
                verify_asset(temporary, filename)
                temporary.replace(path)
            finally:
                temporary.unlink(missing_ok=True)
        assets[filename] = verify_asset(path, filename)
        print(f"{filename}: {assets[filename]['bytes']} bytes, verified", flush=True)
    write_json(source / "source_manifest.json", assets)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--batch-name", required=True)
    download(parser.parse_args().batch_name)
