"""Run provenance: interpreter, packages, lockfile and git state.

This metadata is recorded in ``manifest.json`` and is **outside** the
byte-identity guarantee (it contains a timestamp and machine details).
Only local, read-only ``git`` commands are run; nothing touches the network.
Absolute paths are not recorded.
"""

import hashlib
import platform
import re
import subprocess
from datetime import UTC, datetime, timedelta
from importlib import metadata
from pathlib import Path

import firenet
from firenet.core import JSONObject, JSONValue

_GIT_TIMEOUT_S = 10.0


def _git_bytes(repo_dir: Path, *args: str) -> bytes:
    completed = subprocess.run(
        ["git", "-C", str(repo_dir), *args],
        capture_output=True,
        check=True,
        timeout=_GIT_TIMEOUT_S,
    )
    return completed.stdout


def _git(repo_dir: Path, *args: str) -> str:
    return _git_bytes(repo_dir, *args).decode("utf-8", errors="replace")


def git_info(repo_dir: Path) -> JSONObject:
    """Commit, branch and dirty state of the source tree, or why it is unavailable."""
    try:
        sha = _git(repo_dir, "rev-parse", "HEAD").strip()
        branch = _git(repo_dir, "rev-parse", "--abbrev-ref", "HEAD").strip()
        status = _git(repo_dir, "status", "--porcelain=v1", "--untracked-files=all")
        diff = _git_bytes(repo_dir, "diff", "--no-ext-diff", "--no-textconv", "HEAD", "--binary")
    except (OSError, subprocess.SubprocessError) as exc:
        return {"available": False, "reason": type(exc).__name__}
    entries = [line for line in status.splitlines() if line]
    return {
        "available": True,
        "commit": sha,
        "branch": branch,
        "dirty": bool(entries),
        "changed_paths": len(entries),
        "untracked_paths": sum(line.startswith("??") for line in entries),
        "tracked_diff_sha256": "sha256:" + hashlib.sha256(diff).hexdigest(),
    }


def _package_version(name: str) -> str | None:
    try:
        return metadata.version(name)
    except metadata.PackageNotFoundError:
        return None


def _file_sha256(path: Path) -> str | None:
    try:
        return "sha256:" + hashlib.sha256(path.read_bytes()).hexdigest()
    except OSError:
        return None


def collect_provenance(command: list[str]) -> JSONObject:
    source_dir = Path(firenet.__file__).resolve().parent
    git = git_info(source_dir)
    lock_hash: JSONValue = None
    if git.get("available"):
        try:
            top = Path(_git(source_dir, "rev-parse", "--show-toplevel").strip())
        except (OSError, subprocess.SubprocessError):  # pragma: no cover - git just worked
            top = None
        if top is not None:
            lock_hash = _file_sha256(top / "uv.lock")
    return {
        "created_utc": datetime.now(UTC).isoformat(timespec="seconds"),
        "command": [Path(arg).name if Path(arg).is_absolute() else arg for arg in command],
        "python": {
            "version": platform.python_version(),
            "implementation": platform.python_implementation(),
        },
        "platform": platform.platform(),
        "packages": {
            "firenet": firenet.__version__,
            "simpy": _package_version("simpy"),
        },
        "uv_lock_sha256": lock_hash,
        "git": git,
    }


def validate_provenance(data: JSONObject) -> None:
    """Check declared metadata structure, without trusting the asserted origin."""
    if set(data) != {
        "created_utc",
        "command",
        "python",
        "platform",
        "packages",
        "uv_lock_sha256",
        "git",
    }:
        raise ValueError("unexpected provenance fields")
    if datetime.fromisoformat(str(data["created_utc"])).utcoffset() != timedelta(0):
        raise ValueError("timestamp must be UTC")
    if not isinstance(data["platform"], str) or not data["platform"]:
        raise ValueError("invalid platform")
    command = data["command"]
    if (
        not isinstance(command, list)
        or not command
        or any(type(arg) is not str or Path(arg).is_absolute() for arg in command)
    ):
        raise ValueError("invalid recorded command")
    for key, fields in (
        ("python", {"implementation", "version"}),
        ("packages", {"simpy", "firenet"}),
    ):
        obj = data[key]
        if (
            not isinstance(obj, dict)
            or set(obj) != fields
            or not all(isinstance(v, str) and v for v in obj.values())
        ):
            raise ValueError(f"invalid {key} metadata")
    git = data["git"]
    if not isinstance(git, dict) or type(git.get("available")) is not bool:
        raise ValueError("invalid git metadata")
    if git["available"]:
        if not re.fullmatch("[0-9a-f]{40}|[0-9a-f]{64}", str(git["commit"])):
            raise ValueError("invalid commit")
        changed, untracked = git["changed_paths"], git["untracked_paths"]
        if (
            type(changed) is not int
            or type(untracked) is not int
            or not 0 <= untracked <= changed
            or git["dirty"] is not bool(changed)
        ):
            raise ValueError("inconsistent git status")
        if not isinstance(git["branch"], str) or not re.fullmatch(
            "sha256:[0-9a-f]{64}", str(git["tracked_diff_sha256"])
        ):
            raise ValueError("invalid git details")
    elif not isinstance(git.get("reason"), str):
        raise ValueError("missing git failure reason")
    lock = data["uv_lock_sha256"]
    if lock is not None and not re.fullmatch("sha256:[0-9a-f]{64}", str(lock)):
        raise ValueError("invalid lockfile digest")
