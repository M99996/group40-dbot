"""Run the numbered workflow. Includes paid diagnosis unless --prepare-only is set."""

import argparse

from workflow import collect_and_score, prepare, read_json, run_cases


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--batch-name", help="Unique name for a new batch.")
    parser.add_argument("--prepare-only", action="store_true", help="Stop before all model requests.")
    args = parser.parse_args()
    batch = prepare(args.batch_name)
    if not args.prepare_only:
        run_cases(batch)
        collect_and_score(batch)
        if read_json(batch / "batch.json")["run_stage"] != "finished":
            raise SystemExit("Batch halted before all cases were attempted; partial scores are retained.")
