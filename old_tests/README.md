# Archived experiments

The previous `experiments/` and `results/` trees were moved here together.
They contain the original scripts, protocols, reports, and logs from exploratory
work through the final evaluation. Each experiment keeps its original name in
both trees. Read the [experiment guide](experiments/README.md) and the
[results guide](results/README.md) to find the matching folders.

The scripts and results form a snapshot. The final evaluation includes a frozen
protocol with repository-relative paths and file hashes. To replay an archived
run, restore these two directories to the repository root in a separate checkout
with matching `third_party/DB-GPT` source. The checkout also needs the local
runtime and credentials for that run. Historical commands and links assume that
layout. The archive keeps original line endings for its file hashes.

The active test entry point is in [tests/runner](../tests/runner/README.md).
