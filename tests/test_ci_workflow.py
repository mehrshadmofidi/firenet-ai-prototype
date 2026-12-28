"""Static checks of the CI workflow (no YAML parser is a dependency, so text checks)."""

import json
import re
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

from tests._paths import REPO_ROOT

WORKFLOW = REPO_ROOT / ".github" / "workflows" / "ci.yml"


class CiWorkflowTest(unittest.TestCase):
    def setUp(self) -> None:
        self.text = WORKFLOW.read_text(encoding="utf-8")

    def test_least_privilege(self) -> None:
        self.assertIn("\npermissions:\n  contents: read\n", self.text)
        self.assertNotIn("write", self.text.split("permissions:")[1].split("\n\n")[0])
        self.assertIn("persist-credentials: false", self.text)
        for forbidden in ("pull_request_target", "secrets.", "id-token"):
            self.assertNotIn(forbidden, self.text)

    def test_locked_python_312_checks(self) -> None:
        for required in (
            "uv lock --check",
            "uv sync --locked",
            "uv run --locked ruff check .",
            "uv run --locked ruff format --check .",
            "uv run --locked mypy --strict src/firenet tests scripts",
            "--cov=firenet --cov-branch",
            "scripts/check_coverage.py",
            "python -S -m unittest discover -s tests -t .",
        ):
            self.assertIn(required, self.text)
        self.assertEqual((REPO_ROOT / ".python-version").read_text().strip(), "3.12")
        self.assertNotIn("pip install", self.text)

    def test_action_pins(self) -> None:
        actions = re.findall(r"uses: (\S+)", self.text)
        self.assertEqual(len(actions), 2)
        for action in actions:
            self.assertRegex(action, r"^[\w/-]+@[0-9a-f]{40}$")

    def test_branch_gate(self) -> None:
        tmp = Path(self.enterContext(tempfile.TemporaryDirectory())) / "coverage.json"
        files = {
            f"src/firenet/{name}/x.py": {"summary": {"covered_branches": 850, "num_branches": 1000}}
            for name in ("core", "network", "policies", "metrics")
        }
        for covered, code in [(850, 0), (849, 1)]:
            files["src/firenet/core/x.py"]["summary"]["covered_branches"] = covered
            tmp.write_text(json.dumps({"files": files}), encoding="utf-8")
            result = subprocess.run(
                [sys.executable, str(REPO_ROOT / "scripts/check_coverage.py"), str(tmp)],
                capture_output=True,
            )
            self.assertEqual(result.returncode, code, result.stderr)


if __name__ == "__main__":
    unittest.main()
