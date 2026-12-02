"""Step 02: run case 4 once with live APIs and verify the saved retry trace."""

from retest import cli, smoke_case


if __name__ == "__main__":
    cli(smoke_case, __doc__)
