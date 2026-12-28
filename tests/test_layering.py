"""Static check that subpackages respect the layered architecture.

The allowed dependencies mirror docs/architecture.md and the "Layering rule"
line in each subpackage docstring. The check parses source files with ``ast``
so it never executes package code.
"""

import ast
import tempfile
import unittest
from pathlib import Path

import firenet
from tests._paths import PACKAGE_DIR

ALLOWED: dict[str, frozenset[str]] = {
    "core": frozenset(),
    "simulation": frozenset({"core"}),
    "network": frozenset({"core", "simulation"}),
    "policies": frozenset({"core"}),
    "camara": frozenset({"core", "network"}),
    "mcp": frozenset({"core", "camara"}),
    "metrics": frozenset({"core"}),
    "experiments": frozenset(set(firenet.SUBPACKAGES) - {"experiments", "dashboard"}),
    "dashboard": frozenset({"core", "metrics"}),
}


def _imported_modules(path: Path, package_dir: Path = PACKAGE_DIR) -> set[str]:
    """Return absolute dotted names of every module imported by one file.

    Relative imports are resolved against the file's own package, and
    ``from pkg import name`` also yields ``pkg.name`` because ``name`` may be
    a submodule.
    """
    tree = ast.parse(path.read_text(encoding="utf-8"), filename=str(path))
    package = ["firenet", *path.relative_to(package_dir).with_suffix("").parts[:-1]]
    found: set[str] = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            found.update(alias.name for alias in node.names)
        elif isinstance(node, ast.ImportFrom):
            depth = len(package) + 1 - node.level
            base = package[:depth] if node.level else []
            module = [*base, *(node.module.split(".") if node.module else [])]
            found.add(".".join(module))
            found.update(".".join([*module, alias.name]) for alias in node.names)
    return found


def _firenet_targets(path: Path, subpackage: str, package_dir: Path = PACKAGE_DIR) -> set[str]:
    """Return the other firenet subpackages one source file depends on."""
    targets: set[str] = set()
    for name in _imported_modules(path, package_dir):
        parts = name.split(".")
        if parts[0] == "firenet" and len(parts) > 1 and parts[1] in ALLOWED:
            targets.add(parts[1])
    targets.discard(subpackage)
    return targets


class LayeringTest(unittest.TestCase):
    def test_allowed_table_covers_every_subpackage(self) -> None:
        self.assertEqual(set(ALLOWED), set(firenet.SUBPACKAGES))

    def test_package_root_does_not_wire_layers(self) -> None:
        for path in PACKAGE_DIR.glob("*.py"):
            with self.subTest(file=path.name):
                self.assertEqual(_firenet_targets(path, ""), set())

    def test_no_forbidden_cross_layer_imports(self) -> None:
        for subpackage, allowed in ALLOWED.items():
            for path in sorted((PACKAGE_DIR / subpackage).rglob("*.py")):
                with self.subTest(file=str(path.relative_to(PACKAGE_DIR))):
                    illegal = _firenet_targets(path, subpackage) - allowed
                    self.assertEqual(illegal, set(), f"forbidden imports: {sorted(illegal)}")

    def test_checker_detects_violations(self) -> None:
        """Guard against a vacuous pass while subpackages are still empty."""
        cases = {
            "import firenet.network": {"network"},
            "from firenet.simulation.clock import Clock": {"simulation"},
            "from firenet import camara": {"camara"},
            "from ... import dashboard": {"dashboard"},
            "from ...metrics import kpi": {"metrics"},
            "from ..sibling import x": set(),
            "from ...not_a_layer import x": set(),
            "from . import helpers": set(),
            "import os": set(),
        }
        with tempfile.TemporaryDirectory() as tmp:
            package_dir = Path(tmp) / "firenet"
            module = package_dir / "policies" / "sub" / "mod.py"
            module.parent.mkdir(parents=True)
            for source, expected in cases.items():
                with self.subTest(source=source):
                    module.write_text(source + "\n", encoding="utf-8")
                    targets = _firenet_targets(module, "policies", package_dir)
                    self.assertEqual(targets, expected)


if __name__ == "__main__":
    unittest.main()
