"""The console script is what people actually run.

Every other CLI test calls ``main(args)`` in this process, which proves the
command works but says nothing about the program a user types. A defect in the
entry point itself - a wrong module, a missing ``raise SystemExit``, an exit
code swallowed on the way out - would pass all of them. So at least one path is
run the way the user runs it, in a subprocess, and its answer is compared with
the in-process answer.
"""

from __future__ import annotations

import os
import shutil
import subprocess
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]


def _environment(database: Path) -> dict[str, str]:
    """The environment the installed script would see, aimed at one database."""
    return {
        **os.environ,
        "PYTHONPATH": str(ROOT / "src"),
        "FIELDMARK_DB": str(database),
        "FIELDMARK_ACTOR": "dispatcher@example.com",
        "FIELDMARK_LOG_LEVEL": "error",
        "FIELDMARK_LOG_JSON": "0",
    }


def _entry_point(*args: str, database: Path) -> subprocess.CompletedProcess[str]:
    """Run ``python -m fieldmark`` the way a shell would."""
    return subprocess.run(
        [sys.executable, "-m", "fieldmark", *args],
        capture_output=True,
        text=True,
        env=_environment(database),
        cwd=str(database.parent),
        timeout=120,
        check=False,
    )


def test_the_module_runs_and_says_which_package_it_is(tmp_path: Path) -> None:
    """The subprocess must load this checkout, not another copy on the path."""
    database = tmp_path / "fieldmark.db"
    result = _entry_point("--version", database=database)
    assert result.returncode == 0, result.stderr
    assert result.stdout.strip()

    loaded = subprocess.run(
        [sys.executable, "-c", "import fieldmark; print(fieldmark.__file__)"],
        capture_output=True,
        text=True,
        env=_environment(database),
        timeout=120,
        check=False,
    )
    assert loaded.returncode == 0, loaded.stderr
    assert (
        Path(loaded.stdout.strip()).resolve()
        == (ROOT / "src" / "fieldmark" / "__init__.py").resolve()
    )


@pytest.mark.parametrize("argv", [["report", "revenue"], ["customer", "list"]])
def test_the_entry_point_answers_what_the_function_answers(
    tmp_path: Path, argv: list[str], capsys: pytest.CaptureFixture[str]
) -> None:
    """One book, two roads to it: the script and the function must agree."""
    from fieldmark.cli.main import main

    through_the_script = _entry_point("init", database=tmp_path / "script.db")
    assert through_the_script.returncode == 0, through_the_script.stderr
    scripted = _entry_point(*argv, database=tmp_path / "script.db")
    assert scripted.returncode == 0, scripted.stderr

    in_process = _entry_point("init", database=tmp_path / "function.db")
    assert in_process.returncode == 0, in_process.stderr
    os.environ["FIELDMARK_DB"] = str(tmp_path / "function.db")
    os.environ["FIELDMARK_ACTOR"] = "dispatcher@example.com"
    try:
        status = main(list(argv))
    finally:
        os.environ.pop("FIELDMARK_DB", None)
        os.environ.pop("FIELDMARK_ACTOR", None)
    assert status == 0
    assert capsys.readouterr().out == scripted.stdout


def test_a_failing_command_leaves_a_failing_exit_code(tmp_path: Path) -> None:
    """A script that returns 0 for a refused command makes CI read it as a pass."""
    database = tmp_path / "fieldmark.db"
    assert _entry_point("init", database=database).returncode == 0

    usage = _entry_point("report", "margin", "--contract", "PM-1", database=database)
    assert usage.returncode == 2, usage.stderr

    refused = _entry_point(
        "customer",
        "add",
        "--code",
        "AC",
        "--name",
        "Acme",
        "--email",
        "a@acme.example",
        database=database,
    )
    assert refused.returncode == 0, refused.stderr
    again = _entry_point(
        "customer",
        "add",
        "--code",
        "AC",
        "--name",
        "Acme",
        "--email",
        "a@acme.example",
        database=database,
    )
    assert again.returncode == 2, again.stdout

    unknown = _entry_point("nope", database=database)
    assert unknown.returncode == 2, unknown.stdout


def test_the_installed_script_answers_like_the_module(tmp_path: Path) -> None:
    """The command on PATH is the one a user and a Dockerfile run."""
    script = shutil.which("fieldmark") or str(Path(sys.executable).with_name("fieldmark"))
    if not Path(script).exists():
        pytest.skip("the console script is not installed in this environment")

    database = tmp_path / "fieldmark.db"
    environment = _environment(database)
    installed = subprocess.run(
        [script, "report", "margin", "--contract", "PM-1"],
        capture_output=True,
        text=True,
        env=environment,
        timeout=120,
        check=False,
    )
    module = _entry_point("report", "margin", "--contract", "PM-1", database=database)
    assert installed.returncode == module.returncode == 2, installed.stdout


def test_the_healthcheck_fails_on_a_database_that_is_not_there(tmp_path: Path) -> None:
    """The Docker HEALTHCHECK reads this exit code, so it has to be honest."""
    missing = _entry_point("healthcheck", database=tmp_path / "absent.db")
    assert missing.returncode == 1, missing.stdout
    assert "degraded" in missing.stdout

    database = tmp_path / "fieldmark.db"
    assert _entry_point("init", database=database).returncode == 0
    healthy = _entry_point("healthcheck", database=database)
    assert healthy.returncode == 0, healthy.stdout
