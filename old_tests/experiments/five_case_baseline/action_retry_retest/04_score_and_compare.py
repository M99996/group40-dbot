"""Step 04: score the five saved diagnoses and generate an English comparison."""

from retest import cli, score_and_compare


if __name__ == "__main__":
    cli(score_and_compare, __doc__)
