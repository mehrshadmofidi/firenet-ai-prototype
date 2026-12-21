"""Enforce Phase 1D branch thresholds using unrounded coverage.py counts."""

import json
import sys
from pathlib import Path


def main(report: Path) -> int:
    files = json.loads(report.read_bytes())["files"]
    failed = False
    for package in ("core", "network", "policies", "metrics"):
        prefix = f"src/firenet/{package}/"
        summaries = [v["summary"] for k, v in files.items() if k.startswith(prefix)]
        covered = sum(s["covered_branches"] for s in summaries)
        total = sum(s["num_branches"] for s in summaries)
        print(f"{package}: {covered}/{total} branches")
        if not total or 100 * covered < 85 * total:
            failed = True
    return int(failed)


if __name__ == "__main__":
    sys.exit(main(Path(sys.argv[1])))
