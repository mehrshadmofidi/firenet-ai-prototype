"""FireNet AI V2: a reproducible research framework for emergency network management.

This package is the V2 research codebase. The original V1 academic prototype
(``app.py`` at the repository root) is preserved unchanged and is not part of
this package.
"""

__version__ = "0.1.0.dev0"

SUBPACKAGES: tuple[str, ...] = (
    "core",
    "simulation",
    "network",
    "policies",
    "camara",
    "mcp",
    "metrics",
    "experiments",
    "dashboard",
)

__all__ = ["SUBPACKAGES", "__version__"]
