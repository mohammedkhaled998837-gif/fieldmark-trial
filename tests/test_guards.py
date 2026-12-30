"""The files that hold the project's promises are guarded, not just written.

A runbook, a command reference or a release procedure is only worth what it
costs to lose: if it can be deleted or gutted and the suite still passes, then
nothing was holding it. Each guard file below is named with the text that has to
stay in it, and the same list is written in ``docs/guards.md`` so a reader can
find the test that holds any given promise.
"""

from __future__ import annotations

import ast
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
GUARDS = ROOT / "docs" / "guards.md"

#: file, and the text that must still be in it.
WATCHED: tuple[tuple[str, str], ...] = (
    ("README.md", "report tax"),
    ("docs/command-reference.md", "## Worked example, start to finish"),
    ("CONTRIBUTING.md", "## Releasing"),
    ("CONTRIBUTING.md", "Filtered duplicate lines"),
    ("SECURITY.md", "report"),
    ("CHANGELOG.md", "## [Unreleased]"),
    ("scripts/release.py", "def release_refusals"),
    (".github/workflows/ci.yml", "continue-on-error: true"),
    ("docs/guards.md", "tests/test_guards.py"),
)

#: The floor the suite may not fall below, counted as test functions (pytest
#: collects more, because a parametrised function is several cases). It only
#: ever goes up: 574 cases / 523 functions at 0.20.0.
TEST_FLOOR = 614


@pytest.mark.parametrize(("name", "anchor"), WATCHED)
def test_a_guard_file_still_says_what_it_promised(name: str, anchor: str) -> None:
    path = ROOT / name
    assert path.exists(), f"{name} is gone"
    assert anchor in path.read_text(encoding="utf-8"), f"{name} no longer says {anchor!r}"


def test_the_tracking_file_names_every_guard_it_covers() -> None:
    tracked = GUARDS.read_text(encoding="utf-8")
    for name, _ in WATCHED:
        assert f"`{name}`" in tracked, f"{name} is guarded but not tracked"


def test_the_suite_does_not_shrink() -> None:
    """A deleted test file or a gutted module would show up here."""
    counted = 0
    for path in sorted((ROOT / "tests").glob("test_*.py")):
        tree = ast.parse(path.read_text(encoding="utf-8"))
        counted += sum(
            1
            for node in ast.walk(tree)
            if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef))
            and node.name.startswith("test_")
        )
    assert counted >= TEST_FLOOR, f"the suite fell to {counted} tests from {TEST_FLOOR}"


def test_no_function_holds_more_than_fifteen_paths() -> None:
    """A function a reader has to hold several paths of at once is too heavy.

    The count is written in ``scripts/complexity.py`` so the number is measured
    the same way every time, and this test keeps the whole repository under it.
    """
    import importlib.util

    script = ROOT / "scripts" / "complexity.py"
    spec = importlib.util.spec_from_file_location("complexity", script)
    assert spec is not None
    assert spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    over = [row for row in module.measured(module.sources(ROOT)) if row[0] > module.LIMIT]
    assert over == [], ", ".join(
        f"{score} {name} in {path}:{line}" for score, path, line, name in over
    )
