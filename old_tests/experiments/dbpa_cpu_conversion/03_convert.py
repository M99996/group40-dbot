"""Export D-Bot evidence files with a separate DBPA reference index."""

import argparse
from contextlib import contextmanager, ExitStack
import gzip
import io
import json
from pathlib import Path
import re
import tempfile

from dbpa import batch_path, decode_record, encode_case, read_member, read_sources, sha256, write_json


EXAMPLES = {
    "single/fault3_data.pickle": 0,
    "single/stress_data.pickle": 0,
    "single/normal_data.pickle": 0,
}


@contextmanager
def gzip_writer(path):
    with path.open("xb") as raw:
        with gzip.GzipFile(fileobj=raw, filename="", mode="wb", compresslevel=6, mtime=0) as compressed:
            with io.TextIOWrapper(compressed, encoding="utf-8", newline="\n") as stream:
                yield stream


def write_line(stream, value):
    stream.write(json.dumps(value, separators=(",", ":"), allow_nan=False) + "\n")


def convert(name):
    batch = batch_path(name)
    output = batch / "03_converted"
    if output.exists():
        raise FileExistsError("The batch already contains a conversion. Choose a new batch for a new export.")
    archive, assets, columns, labels, members = read_sources(batch)
    audit_file = batch / "02_audit/schema.json"
    audit = json.loads(audit_file.read_text(encoding="utf-8"))
    if assets != audit["source_assets"] or members != sorted(audit["members"]):
        raise ValueError("The conversion sources do not match the audited archive.")

    with tempfile.TemporaryDirectory(dir=batch, prefix=".convert-") as directory:
        staging = Path(directory) / output.name
        inputs = staging / "inputs"
        inputs.mkdir(parents=True)
        group_counts = {"single": 0, "compound": 0}
        examples = []
        next_id = 1
        with ExitStack() as stack:
            streams = {group: stack.enter_context(gzip_writer(inputs / f"{group}.jsonl.gz"))
                       for group in group_counts}
            references = stack.enter_context(gzip_writer(staging / "reference_index.jsonl.gz"))
            for member in members:
                group = member.split("/", 1)[0]
                records, _ = read_member(archive, member)
                if len(records) != audit["members"][member]["window_count"]:
                    raise ValueError("Member record count differs from the audit: " + member)
                for index, record in enumerate(records):
                    window = decode_record(record, columns, labels)
                    case = encode_case(window)
                    case_id = f"dbpa-32-128-{next_id:06d}"
                    next_id += 1
                    group_counts[group] += 1
                    reference = {
                        "case_id": case_id, "bundle": f"inputs/{group}.jsonl.gz",
                        "bundle_line": group_counts[group], "archive_member": member, "source_record_index": index,
                        "source_label": window.label, "source_label_name": labels[window.label],
                        "source_markers": window.markers, "sample_count": len(window.offsets),
                        "source_wall_clock_start": window.source_times[0].isoformat(),
                        "source_wall_clock_end": window.source_times[-1].isoformat(),
                        "source_timezone": None, "duplicate_time_rows": window.steps[0],
                    }
                    write_line(streams[group], case)
                    write_line(references, reference)
                    if EXAMPLES.get(member) == index:
                        filename = f"inputs/examples/{case_id}.json"
                        write_json(staging / filename, case)
                        examples.append({**reference, "example_file": filename})
                print(member, len(records), "exported", flush=True)
        if sum(group_counts.values()) != audit["window_count"] or len(examples) != len(EXAMPLES):
            raise ValueError("The export does not cover all audited windows and planned examples.")
        artifacts = {file.relative_to(staging).as_posix(): sha256(file)
                     for file in sorted(staging.rglob("*")) if file.is_file()}
        write_json(staging / "conversion_summary.json", {
            "schema_audit_sha256": sha256(audit_file), "source_archive_sha256": assets[archive.name]["sha256"],
            "case_count": sum(group_counts.values()), "bundle_case_counts": group_counts,
            "examples": examples, "artifacts_sha256": artifacts,
        })
        if not staging.resolve().is_relative_to(batch) or output.resolve().parent != batch:
            raise ValueError("The staged export and its output must stay inside this batch.")
        staging.rename(output)
    print(f"Exported {sum(group_counts.values())} D-Bot windows and {len(examples)} standalone examples.", flush=True)


def export_case(name, case_id):
    if not re.fullmatch(r"dbpa-32-128-\d{6}", case_id):
        raise ValueError("Use a case ID from the DBPA reference index.")
    output = batch_path(name) / "03_converted"
    with gzip.open(output / "reference_index.jsonl.gz", "rt", encoding="utf-8") as references:
        entry = next((row for line in references if (row := json.loads(line))["case_id"] == case_id), None)
    if entry is None:
        raise ValueError("The requested DBPA case ID was not found.")
    if entry["bundle"] not in {"inputs/single.jsonl.gz", "inputs/compound.jsonl.gz"}:
        raise ValueError("The reference index points to an unknown bundle.")
    bundle = output / entry["bundle"]
    with gzip.open(bundle, "rt", encoding="utf-8") as stream:
        case = next(json.loads(line) for number, line in enumerate(stream, 1) if number == entry["bundle_line"])
    path = output / "inputs/cases" / f"{entry['case_id']}.json"
    write_json(path, case)
    print(path)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--batch-name", required=True)
    parser.add_argument("--export-case", help="Write one previously converted case to a standalone JSON file.")
    args = parser.parse_args()
    if args.export_case:
        export_case(args.batch_name, args.export_case)
    else:
        convert(args.batch_name)
