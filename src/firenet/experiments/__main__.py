"""Command-line interface for reproducible experiment runs.

Usage::

    python -m firenet.experiments run CONFIG.toml --seed N [--output DIR]
    python -m firenet.experiments verify RUN_DIR

``run`` executes every configured policy on every replication seed derived
from ``--seed`` and writes the artifacts into a new directory (default
``results/<experiment_id>/seed-<N>``). An existing directory is never
overwritten. ``verify`` checks a run directory's hashes and compares all
deterministic files with a local replay.
"""

import argparse
import sys
from pathlib import Path

from firenet.core import MAX_SEED
from firenet.experiments.artifacts import DISCLAIMER, verify_run, write_run
from firenet.experiments.config import ConfigError, config_sha256, load_config
from firenet.experiments.provenance import collect_provenance
from firenet.experiments.runner import run_experiment


def _seed(text: str) -> int:
    try:
        value = int(text, 10)
    except ValueError:
        raise argparse.ArgumentTypeError(f"not an integer: {text!r}") from None
    if not 0 <= value <= MAX_SEED:
        raise argparse.ArgumentTypeError(f"seed must be in 0..{MAX_SEED}")
    return value


def _parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="python -m firenet.experiments")
    commands = parser.add_subparsers(dest="command", required=True)
    run = commands.add_parser("run", help="run an experiment configuration")
    run.add_argument("config", type=Path, help="TOML experiment configuration")
    run.add_argument("--seed", type=_seed, required=True, help="root seed (0 .. 2**64-1)")
    run.add_argument("--output", type=Path, default=None, help="new directory for the results")
    verify = commands.add_parser("verify", help="verify a run directory")
    verify.add_argument("run_dir", type=Path)
    return parser


def main(argv: list[str] | None = None) -> int:
    args = _parser().parse_args(argv)
    if args.command == "verify":
        problems = verify_run(args.run_dir)
        for problem in problems:
            print(f"FAIL: {problem}", file=sys.stderr)
        if not problems:
            print(f"OK: {args.run_dir} verifies (hashes and deterministic replay match)")
        return 1 if problems else 0

    try:
        config = load_config(args.config)
    except ConfigError as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 2
    output = args.output or Path("results") / config.experiment_id / f"seed-{args.seed}"
    if output.exists():
        print(f"error: {output} already exists; refusing to overwrite results", file=sys.stderr)
        return 2
    command = ["python -m firenet.experiments", "run", args.config.name, "--seed", str(args.seed)]
    try:
        run = run_experiment(config, args.seed)
        write_run(run, output, collect_provenance(command))
    except (OSError, ValueError, ArithmeticError) as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 2
    print(f"experiment {config.experiment_id} (config {config_sha256(config)[:19]}...)")
    print(
        f"root seed {args.seed}: {config.replications} replication(s) x "
        f"{len(config.policies)} policies -> {output}"
    )
    print(f"exogenous mode: {config.exogenous.mode.value} (one realization per replication)")
    print(DISCLAIMER)
    return 0


if __name__ == "__main__":
    sys.exit(main())
