"""Step 01: freeze the retest configuration and run offline checks."""

from retest import cli, prepare_retest


if __name__ == "__main__":
    cli(prepare_retest, __doc__, prepare=True)
