"""Guards on the repository itself.

These tests fail when a working note, a secret, a direct database write or a
debug print slips into the tree, so the rules are enforced by the build rather
than by memory.
"""

from __future__ import annotations

from pathlib import Path

import pytest

PROJECT_ROOT = Path(__file__).resolve().parent.parent
PACKAGE = PROJECT_ROOT / "src" / "fieldmark"

FORBIDDEN_NOTES = (
    "STATE.md",
    "TODO.md",
    "PLAN.md",
    "NOTES.md",
    "SCRATCH.md",
    "JOURNAL.md",
    "PROGRESS.md",
)

REQUIRED_IGNORES = (
    ".env",
    "*.log",
    "__pycache__/",
    ".pytest_cache/",
    ".ruff_cache/",
    ".mypy_cache/",
    ".coverage",
    "htmlcov/",
    "dist/",
    "build/",
    "*.egg-info/",
    ".venv/",
    "node_modules/",
    ".DS_Store",
    "STATE.md",
    "TODO.md",
)

PERSISTENCE = "db/"


def _is_persistence(relative: str) -> bool:
    return relative.startswith(PERSISTENCE)


def tracked_python_files() -> list[Path]:
    return sorted(PACKAGE.rglob("*.py"))


def test_no_working_notes_are_shipped() -> None:
    for name in FORBIDDEN_NOTES:
        assert not (PROJECT_ROOT / name).exists(), f"{name} is internal working state"


def test_gitignore_covers_the_required_patterns() -> None:
    patterns = (PROJECT_ROOT / ".gitignore").read_text(encoding="utf-8").splitlines()
    for pattern in REQUIRED_IGNORES:
        assert pattern in patterns, f".gitignore is missing {pattern}"


def test_only_the_persistence_layer_talks_to_the_driver() -> None:
    offenders = []
    for path in tracked_python_files():
        relative = path.relative_to(PACKAGE).as_posix()
        if _is_persistence(relative):
            continue
        text = path.read_text(encoding="utf-8")
        if "connection.execute(" in text or "sqlite3.connect" in text:
            offenders.append(relative)
    assert offenders == [], f"these modules bypass the store: {offenders}"


def test_no_module_imports_the_driver_outside_persistence() -> None:
    offenders = []
    for path in tracked_python_files():
        relative = path.relative_to(PACKAGE).as_posix()
        if _is_persistence(relative):
            continue
        text = path.read_text(encoding="utf-8")
        if "import sqlite3" in text:
            offenders.append(relative)
    assert offenders == []


@pytest.mark.parametrize("marker", ["TODO", "FIXME", "XXX", "print("])
def test_source_has_no_markers_or_debug_prints(marker: str) -> None:
    offenders = [
        path.relative_to(PACKAGE).as_posix()
        for path in tracked_python_files()
        if marker in path.read_text(encoding="utf-8")
    ]
    assert offenders == [], f"{marker!r} appears in {offenders}"


def test_every_module_has_a_docstring() -> None:
    missing = []
    for path in tracked_python_files():
        text = path.read_text(encoding="utf-8").lstrip()
        if not text.startswith('"""') and not text.startswith('r"""'):
            missing.append(path.relative_to(PACKAGE).as_posix())
    assert missing == [], f"modules without a docstring: {missing}"


def test_the_package_version_matches_the_newest_release_in_the_changelog() -> None:
    """A version nobody released, or a release nobody bumped, is a lie to the user."""
    import re

    from fieldmark.version import __version__

    changelog = (PROJECT_ROOT / "CHANGELOG.md").read_text(encoding="utf-8")
    released = re.findall(r"^## \[(\d+\.\d+\.\d+)\]", changelog, flags=re.MULTILINE)
    assert released, "the changelog has no released version heading"
    assert __version__ == released[0], (
        f"the package says {__version__} but the newest release is {released[0]}"
    )


def test_every_top_level_command_is_named_in_the_readme() -> None:
    """A README that has stopped listing the commands is a README nobody trusts."""
    from fieldmark.cli.main import cli

    readme = (PROJECT_ROOT / "README.md").read_text(encoding="utf-8")
    missing = [name for name in cli.commands if f"`{name}" not in readme]
    assert not missing, f"the README does not mention: {', '.join(sorted(missing))}"


def test_the_readme_counts_the_reports_the_parser_holds() -> None:
    """A number in the README is a claim, and a claim is checked, not remembered.

    The README said thirty-three reports while the parser held thirty-seven:
    four new reports had been added and the sentence nobody tests had not.
    """
    from fieldmark.cli.main import cli

    reports = len(cli.commands["report"].commands)
    readme = (PROJECT_ROOT / "README.md").read_text(encoding="utf-8")
    words = {
        33: "Thirty-three",
        37: "Thirty-seven",
        38: "Thirty-eight",
        39: "Thirty-nine",
        40: "Forty",
        41: "Forty-one",
        42: "Forty-two",
        43: "Forty-three",
        44: "Forty-four",
        45: "Forty-five",
        46: "Forty-six",
        47: "Forty-seven",
        48: "Forty-eight",
        49: "Forty-nine",
        50: "Fifty",
        51: "Fifty-one",
        52: "Fifty-two",
        53: "Fifty-three",
        54: "Fifty-four",
        55: "Fifty-five",
        56: "Fifty-six",
        57: "Fifty-seven",
        58: "Fifty-eight",
        59: "Fifty-nine",
        60: "Sixty",
        61: "Sixty-one",
        62: "Sixty-two",
        63: "Sixty-three",
        64: "Sixty-four",
        65: "Sixty-five",
        66: "Sixty-six",
        67: "Sixty-seven",
        68: "Sixty-eight",
        69: "Sixty-nine",
        70: "Seventy",
        71: "Seventy-one",
        72: "Seventy-two",
        73: "Seventy-three",
        74: "Seventy-four",
        75: "Seventy-five",
        76: "Seventy-six",
        77: "Seventy-seven",
        78: "Seventy-eight",
        79: "Seventy-nine",
        80: "Eighty",
        81: "Eighty-one",
        82: "Eighty-two",
        83: "Eighty-three",
        84: "Eighty-four",
        85: "Eighty-five",
    }
    assert words[reports] in readme, f"the README does not say {words[reports]} reports"


def test_no_release_in_the_changelog_is_empty() -> None:
    """An empty release is an entry that went to the wrong heading.

    Entries for five releases ended up under one older heading, because the
    heading they were appended to was found by a string that also matched
    further down the file. Nothing checked, so nothing said so.
    """
    import re

    changelog = (PROJECT_ROOT / "CHANGELOG.md").read_text(encoding="utf-8")
    heads = list(re.finditer(r"^## \[([^\]]+)\][^\n]*$", changelog, flags=re.MULTILINE))
    empty = []
    for index, head in enumerate(heads):
        end = heads[index + 1].start() if index + 1 < len(heads) else len(changelog)
        body = changelog[head.end() : end]
        if head.group(1) == "Unreleased":
            continue
        if not any(line.startswith(("- ", "* ", "### ")) for line in body.splitlines()):
            empty.append(head.group(1))
    assert empty == [], f"releases with no entry: {', '.join(empty)}"


def test_the_module_map_names_each_module_once_and_its_own_functions() -> None:
    """A module listed twice says two things, and a grouping named elsewhere misleads."""
    import re

    text = (PROJECT_ROOT / "docs" / "architecture.md").read_text(encoding="utf-8")
    rows = re.findall(r"^\| `([\w/]+\.py)` \| (.*) \|$", text, flags=re.MULTILINE)
    modules = [module for module, _ in rows]
    assert len(modules) > 100
    assert sorted(modules) == sorted(set(modules))
    for module, description in rows:
        source = (PACKAGE / module).read_text(encoding="utf-8")
        for name in re.findall(r"`([a-z_]+_by_(?!contract\b)[a-z_]+)`", description):
            assert f"def {name}(" in source, f"{module} doesn't define {name}"


def test_no_database_file_is_committed() -> None:
    """A probe that pointed a command at a bare name left SQLite files in the tree.

    Three of them were committed by a `git add -A` nobody read, and a database
    of a test run is not part of the project: it is generated, it is binary and
    it changes every time.
    """
    import subprocess

    tracked = subprocess.run(
        ["git", "ls-files", "-z"], cwd=PROJECT_ROOT, capture_output=True, check=True
    ).stdout.split(b"\0")
    found = []
    for name in tracked:
        if not name:
            continue
        path = PROJECT_ROOT / name.decode()
        if not path.is_file() or path.stat().st_size > 5_000_000:
            continue
        with path.open("rb") as handle:
            head = handle.read(16)
        if head == b"SQLite format 3\x00":
            found.append(path.relative_to(PROJECT_ROOT).as_posix())
    assert found == [], f"databases committed: {found}"
