"""Step 01: freeze a batch, run offline checks, and start PostgreSQL. No model calls."""

import argparse

from workflow import prepare


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--batch-name", help="Unique name; defaults to a UTC timestamp.")
    args = parser.parse_args()
    prepare(args.batch_name)
