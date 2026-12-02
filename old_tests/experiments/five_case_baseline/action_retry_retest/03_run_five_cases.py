"""Step 03: run one live diagnosis per case after the smoke check passes."""

from retest import cli, run_full_retest


if __name__ == "__main__":
    cli(run_full_retest, __doc__)
