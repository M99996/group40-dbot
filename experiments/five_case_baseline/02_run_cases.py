"""Step 02: run five cases sequentially. Makes paid model and embedding requests."""

import argparse

from workflow import run_cases


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--batch", required=True, help="Prepared batch name or path.")
    args = parser.parse_args()
    run_cases(args.batch)
