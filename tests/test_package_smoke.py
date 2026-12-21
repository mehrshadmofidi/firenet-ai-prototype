"""Smoke tests: the package imports cleanly and its metadata is consistent."""

import importlib
import subprocess
import sys
import tomllib
import unittest

import firenet
from tests._paths import PACKAGE_DIR, REPO_ROOT, SRC_DIR

# Heavy or optional dependencies that must never load as a side effect of
# importing the package.
FORBIDDEN_IMPORT_SIDE_EFFECTS = ("streamlit", "pandas", "simpy")


class PackageSmokeTest(unittest.TestCase):
    def test_version_matches_pyproject(self) -> None:
        with (REPO_ROOT / "pyproject.toml").open("rb") as fh:
            project = tomllib.load(fh)["project"]
        self.assertEqual(project["version"], firenet.__version__)

    def test_pyproject_targets_python_312(self) -> None:
        with (REPO_ROOT / "pyproject.toml").open("rb") as fh:
            project = tomllib.load(fh)["project"]
        self.assertEqual(project["requires-python"], ">=3.12,<3.13")
        self.assertEqual((REPO_ROOT / ".python-version").read_text().strip(), "3.12")

    def test_no_license_declared_yet(self) -> None:
        # Guard: a license may only be added once contributor ownership and
        # permission are confirmed (see AGENTS.md).
        with (REPO_ROOT / "pyproject.toml").open("rb") as fh:
            project = tomllib.load(fh)["project"]
        self.assertNotIn("license", project)
        self.assertFalse((REPO_ROOT / "LICENSE").exists())

    def test_declared_subpackages_match_directories(self) -> None:
        on_disk = {
            p.name for p in PACKAGE_DIR.iterdir() if p.is_dir() and (p / "__init__.py").exists()
        }
        self.assertEqual(on_disk, set(firenet.SUBPACKAGES))

    def test_every_subpackage_imports_and_is_documented(self) -> None:
        for name in firenet.SUBPACKAGES:
            with self.subTest(subpackage=name):
                module = importlib.import_module(f"firenet.{name}")
                doc = module.__doc__ or ""
                self.assertTrue(doc.strip(), f"firenet.{name} has no docstring")
                self.assertIn("Layering rule:", doc)
                self.assertIn("Status:", doc)

    def test_import_has_no_heavy_side_effects(self) -> None:
        # A test runner or another test may already have imported these packages.
        probe = """
import importlib
import sys

sys.path.insert(0, sys.argv[1])
import firenet

for name in firenet.SUBPACKAGES:
    importlib.import_module(f"firenet.{name}")
print(*sorted(set(sys.argv[2:]).intersection(sys.modules)))
"""
        result = subprocess.run(
            [sys.executable, "-I", "-c", probe, str(SRC_DIR), *FORBIDDEN_IMPORT_SIDE_EFFECTS],
            capture_output=True,
            text=True,
        )
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(result.stdout.strip(), "")

    def test_py_typed_marker_present(self) -> None:
        self.assertTrue((PACKAGE_DIR / "py.typed").is_file())


if __name__ == "__main__":
    unittest.main()
