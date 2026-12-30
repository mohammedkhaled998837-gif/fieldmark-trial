#!/usr/bin/env python3
"""Audit what a user actually installs, not the tools used to build it.

A lock file holds the whole development set, so an advisory in a tool that
never ships - a test runner, a linter, an audit tool of its own - fails the
build while the package a user installs is clean. This script reads the runtime
dependencies out of ``pyproject.toml``, writes them to a temporary requirements
file, and hands that to ``pip-audit``. Development-only packages are out of
scope here and are recorded in ``SECURITY.md`` when an advisory in one cannot be
fixed on the oldest Python the project supports.
"""

from __future__ import annotations

import re
import subprocess
import sys
import tempfile
from pathlib import Path

try:  # Python 3.11 and later read the file with the standard library.
    import tomllib
except ModuleNotFoundError:  # the oldest Python the project supports has none
    tomllib = None  # type: ignore[assignment]

ROOT = Path(__file__).resolve().parent.parent
PYPROJECT = ROOT / "pyproject.toml"


#: The dependencies block, which is a list of quoted strings and nothing else.
_DEPENDENCIES = re.compile(r"^dependencies\s*=\s*\[(.*?)\]", re.DOTALL | re.MULTILINE)
_QUOTED = re.compile(r"\"([^\"]+)\"")


def _read_with_tomllib(text: bytes) -> list[str]:
    if tomllib is None:  # pragma: no cover - only reachable on a Python without it
        raise RuntimeError("tomllib is not available on this interpreter")
    return list(tomllib.loads(text.decode("utf-8"))["project"].get("dependencies", []))


def _read_without_tomllib(text: str) -> list[str]:
    """Read the dependencies block on a Python that has no tomllib (3.10).

    The block this project writes holds one quoted requirement per line, so the
    quoted strings inside it are the list; a requirement that ever needs
    anything more exotic than that would fail the test beside this function.
    """
    found = _DEPENDENCIES.search(text)
    if found is None:
        return []
    return _QUOTED.findall(found.group(1))


def runtime_requirements(pyproject: Path = PYPROJECT) -> list[str]:
    """The dependencies that ship with the package, as written in pyproject."""
    raw = pyproject.read_bytes()
    if tomllib is not None:
        return _read_with_tomllib(raw)
    return _read_without_tomllib(raw.decode("utf-8"))


def write_requirements(destination: Path, requirements: list[str]) -> Path:
    """Write the runtime set as a requirements file pip-audit can read."""
    destination.write_text("\n".join(requirements) + "\n", encoding="utf-8")
    return destination


def audit(requirements: list[str], *, python: str = sys.executable) -> int:
    """Run pip-audit over the runtime set, returning its status."""
    with tempfile.TemporaryDirectory() as directory:
        target = write_requirements(Path(directory) / "runtime.txt", requirements)
        completed = subprocess.run(
            [python, "-m", "pip_audit", "--requirement", str(target), "--strict"],
            cwd=ROOT,
            check=False,
        )
        return completed.returncode


def main(argv: list[str] | None = None) -> int:
    arguments = list(sys.argv[1:] if argv is None else argv)
    requirements = runtime_requirements()
    if not requirements:
        print("no runtime dependencies to audit", file=sys.stderr)
        return 1
    if "--print" in arguments:
        print("\n".join(requirements))
        return 0
    print(f"auditing {len(requirements)} runtime dependencies", file=sys.stderr)
    return audit(requirements)


if __name__ == "__main__":
    raise SystemExit(main())
