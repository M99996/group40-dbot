"""Step 03: score saved responses and generate an English analysis offline."""

import argparse

from workflow import collect_and_score
from analysis_report import generate_analysis


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--batch", required=True, help="Prepared batch name or path.")
    parser.add_argument("--analysis-only", action="store_true", help="Generate analysis for a scored batch, preserving scores and historical source hashes.")
    parser.add_argument("--replace-analysis", action="store_true", help="Replace derived English analysis files only.")
    args = parser.parse_args()
    if args.replace_analysis and not args.analysis_only:
        parser.error("--replace-analysis requires --analysis-only")
    if args.analysis_only:
        generate_analysis(args.batch, overwrite=args.replace_analysis)
    else:
        collect_and_score(args.batch)
