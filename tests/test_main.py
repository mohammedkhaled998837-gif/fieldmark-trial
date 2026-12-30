"""The entry point itself: help, version and a command nobody wrote."""

from __future__ import annotations

import subprocess
import sys

from fieldmark.cli.main import main
from fieldmark.version import __version__


def test_no_arguments_prints_help_and_is_unusable_input(env, capsys) -> None:
    assert main([]) == 2
    captured = capsys.readouterr()
    assert "Usage:" in captured.out + captured.err


def test_version_is_reported(env, capsys) -> None:
    assert main(["--version"]) == 0
    assert __version__ in capsys.readouterr().out


def test_an_unknown_command_is_unusable_input(env, capsys) -> None:
    assert main(["customer", "explode"]) == 2
    assert "No such command" in capsys.readouterr().err


def test_the_module_runs_as_a_program() -> None:
    completed = subprocess.run(
        [sys.executable, "-m", "fieldmark", "--version"],
        capture_output=True,
        text=True,
        check=False,
    )
    assert completed.returncode == 0
    assert __version__ in completed.stdout
