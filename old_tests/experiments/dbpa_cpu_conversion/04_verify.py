"""Compare the converted files with the archive and the native D-Bot reader."""

import argparse
from collections import Counter
from contextlib import ExitStack
import gzip
import json
import sys

import numpy as np

from dbpa import CPU_COLUMNS, CONTEXT_COLUMNS, TIME_BASIS, batch_path, decode_record, read_member, read_sources, sha256, write_json
from offline_audit.audit_cases_offline import block_network, native_helpers
from prepare_runtime import diagnostic_input_bytes


def verify(name):
    sys.addaudithook(block_network)
    batch = batch_path(name)
    output = batch / "03_converted"
    summary = json.loads((output / "conversion_summary.json").read_text(encoding="utf-8"))
    if sha256(batch / "02_audit/schema.json") != summary["schema_audit_sha256"]:
        raise ValueError("The export no longer matches the audited schema.")
    for path, expected in summary["artifacts_sha256"].items():
        if sha256(output / path) != expected:
            raise ValueError("Exported artifact changed: " + path)
    archive, assets, columns, labels, members = read_sources(batch)
    if assets[archive.name]["sha256"] != summary["source_archive_sha256"]:
        raise ValueError("The source archive differs from the converted archive.")
    detector, lookup, _ = native_helpers()

    counts = Counter()
    sample_count = 0
    duplicate_rows = 0
    examples = {item["case_id"]: item for item in summary["examples"]}
    verified_examples = {}
    with ExitStack() as stack:
        bundles = {group: stack.enter_context(gzip.open(output / f"inputs/{group}.jsonl.gz", "rt", encoding="utf-8"))
                   for group in summary["bundle_case_counts"]}
        references = stack.enter_context(gzip.open(output / "reference_index.jsonl.gz", "rt", encoding="utf-8"))
        for member in members:
            group = member.split("/", 1)[0]
            records, _ = read_member(archive, member)
            for index, record in enumerate(records):
                case = json.loads(next(bundles[group]))
                reference = json.loads(next(references))
                window = decode_record(record, columns, labels)
                counts[group] += 1
                sample_count += len(window.offsets)
                duplicate_rows += window.steps[0]
                case_id = f"dbpa-32-128-{sum(counts.values()):06d}"
                expected_reference = {
                    "case_id": case_id, "archive_member": member, "source_record_index": index,
                    "source_label": window.label, "source_label_name": labels[window.label],
                    "source_markers": window.markers, "sample_count": len(window.offsets),
                    "source_wall_clock_start": window.source_times[0].isoformat(),
                    "source_wall_clock_end": window.source_times[-1].isoformat(),
                    "source_timezone": None, "duplicate_time_rows": window.steps[0],
                    "bundle": f"inputs/{group}.jsonl.gz", "bundle_line": counts[group],
                }
                if reference != expected_reference:
                    raise ValueError("Reference or source provenance differs for " + case_id)
                if (set(case) != {"start_time", "end_time", "alerts", "workload", "slow_queries", "metric_series", "exceptions"}
                        or case["alerts"] != [] or case["slow_queries"] != [] or case["workload"] != {}
                        or case["start_time"] != "0" or case["end_time"] != str(window.offsets[-1])
                        or json.loads(diagnostic_input_bytes(case)) != case):
                    raise ValueError("Unexpected D-Bot evidence fields for " + case_id)
                for key, column in CPU_COLUMNS.items():
                    series = lookup(case, key)
                    if (series["status"] != "available" or series["unit"] != "percent"
                            or series["source_column"] != column or series["time_basis"] != TIME_BASIS
                            or series["values"] != window.values[key] or series["timestamps"] != window.offsets):
                        raise ValueError(f"{case_id} did not preserve {key} through the D-Bot reader.")
                for key in CONTEXT_COLUMNS:
                    if lookup(case, key)["values"] != window.values[key]:
                        raise ValueError(f"{case_id} did not preserve {key} through the D-Bot reader.")
                if case_id in examples:
                    path = output / examples[case_id]["example_file"]
                    if json.loads(path.read_text(encoding="utf-8")) != case:
                        raise ValueError("The standalone example differs from its bundle row.")
                    statistic, abnormal = detector(np.array(window.values["cpu_usage"], dtype=float))
                    verified_examples[case_id] = {
                        "native_reader_status": "available",
                        "sample_count": len(window.offsets), "max_user_cpu_percent": max(window.values["cpu_usage"]),
                        "detector_statistic": float(statistic), "detector_is_abnormal": bool(abnormal),
                    }
            print(member, len(records), "verified", flush=True)
        if next(references, None) is not None or any(next(stream, None) is not None for stream in bundles.values()):
            raise ValueError("The export contains rows with no source records.")
    if dict(counts) != summary["bundle_case_counts"] or set(verified_examples) != set(examples):
        raise ValueError("The full verification count differs from the converted files.")
    write_json(batch / "04_verification/verification.json", {
        "verified_cases": sum(counts.values()), "verified_samples": sample_count,
        "duplicate_time_rows_preserved": duplicate_rows, "bundle_case_counts": dict(counts),
        "verified_order_and_source_labels": True, "evidence_only_projection_preserved_cases": True,
        "native_examples": verified_examples, "model_calls": 0,
    })
    print(f"Verified {sum(counts.values())} exported cases with the native D-Bot metric reader.", flush=True)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--batch-name", required=True)
    verify(parser.parse_args().batch_name)
