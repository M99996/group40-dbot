"""Audit each source member and write a machine-readable schema report."""

import argparse
from collections import Counter

from dbpa import CPU_COLUMNS, CONTEXT_COLUMNS, TIME_BASIS, batch_path, decode_record, read_member, read_sources, write_json


def inspect(name):
    batch = batch_path(name)
    archive, assets, columns, labels, members = read_sources(batch)
    member_reports = {}
    for member in members:
        records, protocol = read_member(archive, member)
        counts = Counter()
        record_layouts = Counter()
        steps = Counter()
        label_counts = Counter()
        cpu_min, cpu_max = 100.0, 0.0
        duplicate_windows = 0
        first, last = None, None
        for record in records:
            window = decode_record(record, columns, labels)
            counts[len(window.offsets)] += 1
            record_layouts[str(len(record))] += 1
            label_counts[window.label] += 1
            window_steps = window.steps
            steps.update(window_steps)
            duplicate_windows += bool(window_steps[0])
            cpu_min = min(cpu_min, min(window.values["cpu_usage"]))
            cpu_max = max(cpu_max, max(window.values["cpu_usage"]))
            first = min(first, window.source_times[0]) if first else window.source_times[0]
            last = max(last, window.source_times[-1]) if last else window.source_times[-1]
        member_reports[member] = {
            "pickle_protocol": protocol, "window_count": len(records),
            "row_count": sum(length * count for length, count in counts.items()),
            "window_lengths": dict(sorted(counts.items())), "record_arities": dict(record_layouts),
            "raw_label_counts": dict(label_counts), "source_first_wall_time": first.isoformat(),
            "source_last_wall_time": last.isoformat(), "step_seconds": dict(sorted(steps.items())),
            "duplicate_time_windows": duplicate_windows, "duplicate_time_rows": steps[0],
            "user_cpu_min_percent": cpu_min, "user_cpu_max_percent": cpu_max,
        }
        print(member, len(records), "windows", flush=True)
    output = {
        "source_assets": assets,
        "member_count": len(members),
        "window_count": sum(item["window_count"] for item in member_reports.values()),
        "row_count": sum(item["row_count"] for item in member_reports.values()),
        "first_column": "datetime.datetime without timezone information",
        "metric_columns": columns,
        "sample_row_width": len(columns) + 1,
        "record_layouts": {"2": ["samples", "source label"], "3": ["samples", "integer source markers", "source label"]},
        "runtime_time_basis": TIME_BASIS, "source_label_names": labels,
        "cpu_mappings": CPU_COLUMNS, "legacy_context_mappings": CONTEXT_COLUMNS,
        "members": member_reports,
    }
    write_json(batch / "02_audit/schema.json", output)
    print(f"Inspected {len(members)} members, {output['window_count']} windows, and {output['row_count']} samples.", flush=True)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--batch-name", required=True)
    inspect(parser.parse_args().batch_name)
