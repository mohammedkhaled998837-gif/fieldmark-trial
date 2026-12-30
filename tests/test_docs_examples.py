"""The command reference is executed, not just read.

Every line of the worked example in ``docs/command-reference.md`` is run
against a fresh database, in the order it is written. A documented command that
stops working fails this test, so the page cannot drift away from the program.
"""

from __future__ import annotations

import re
import shlex
from pathlib import Path

import click
import pytest

from fieldmark.cli.main import main

REFERENCE = Path(__file__).resolve().parent.parent / "docs" / "command-reference.md"
MARKER = "## Worked example, start to finish"


def documented_commands() -> list[list[str]]:
    """The argv of every documented command, in document order."""
    text = REFERENCE.read_text(encoding="utf-8")
    if MARKER not in text:
        return []
    section = text.split(MARKER, 1)[1]
    block = section.split("```bash", 1)[1].split("```", 1)[0]
    return [
        shlex.split(line)[1:]
        for line in block.splitlines()
        if line.startswith("fieldmark ") and shlex.split(line)[0] == "fieldmark"
    ]


def test_the_reference_documents_a_full_run() -> None:
    assert len(documented_commands()) >= 15


def test_every_documented_command_runs(env, tmp_path, monkeypatch, capsys) -> None:
    monkeypatch.chdir(tmp_path)
    for command in documented_commands():
        status = main(command)
        capsys.readouterr()
        assert status == 0, f"documented command failed: fieldmark {' '.join(command)}"


def test_the_reference_names_every_command_group() -> None:
    text = REFERENCE.read_text(encoding="utf-8")
    for heading in (
        "## init",
        "## healthcheck",
        "## metrics",
        "## backup",
        "## customer",
        "## site",
        "## asset",
    ):
        assert heading in text


@pytest.mark.parametrize("option", ["--db", "--actor", "--json", "--log-level", "--version"])
def test_the_global_options_are_documented(option: str) -> None:
    assert option in REFERENCE.read_text(encoding="utf-8")


def test_every_command_is_in_the_reference() -> None:
    """A command nobody documented is a command nobody can find."""
    from fieldmark.cli.main import cli

    reference = REFERENCE.read_text(encoding="utf-8")
    missing: list[str] = []
    for name, command in cli.commands.items():
        if isinstance(command, click.Group):
            for sub_name in command.commands:
                if f"{name} {sub_name}" not in reference:
                    missing.append(f"{name} {sub_name}")
        elif name not in reference:
            missing.append(name)
    assert missing == []


def reference_commands() -> list[list[str]]:
    """The argv of every command named in the reference tables."""
    from fieldmark.cli.main import cli

    names = set(cli.commands)
    found: list[list[str]] = []
    for line in REFERENCE.read_text(encoding="utf-8").splitlines():
        if not line.startswith("| `"):
            continue
        argv = shlex.split(line.split("`", 2)[1])
        if argv and argv[0] in names:
            found.append(argv)
    return found


def resolves_to_a_command(argv: list[str]) -> bool:
    """Whether the parser walks this argv down to a command of its own."""
    from fieldmark.cli.main import cli

    node: click.Command = cli
    for token in argv:
        if token.startswith("-"):
            continue
        if isinstance(node, click.Group) and token in node.commands:
            node = node.commands[token]
            continue
        break
    return node is not cli and not isinstance(node, click.Group)


def test_the_reference_table_lists_commands() -> None:
    assert len(reference_commands()) >= 40


def test_every_documented_command_is_wired_to_the_parser() -> None:
    """A command in the reference that the parser does not know is a lie."""
    unwired = [" ".join(argv) for argv in reference_commands() if not resolves_to_a_command(argv)]
    assert unwired == []


def test_every_command_the_changelog_names_is_wired_and_documented() -> None:
    """A surface announced in the changelog has to exist where it is announced."""
    changelog = Path(__file__).resolve().parent.parent / "CHANGELOG.md"
    text = changelog.read_text(encoding="utf-8").split("## [0.1", 1)[0]
    named = {
        match.strip()
        for match in re.findall(r"`([a-z]+(?: [a-z-]+)+)`", text)
        if match.split()[0] in {"report", "invoice", "workorder", "asset", "contract"}
    }
    documented = {" ".join(argv[:2]) for argv in reference_commands()}
    missing = sorted(name for name in named if name not in documented)
    assert missing == []


@pytest.mark.parametrize(
    "argv",
    [
        ["report", "tax", "--year", "2026"],
        ["report", "tax", "--year", "2026", "--until", "2026-03-31"],
        ["report", "profitability"],
        ["report", "profitability", "--days", "30"],
        ["report", "credits"],
        ["report", "credits", "--days", "30"],
        ["report", "payments"],
        ["report", "payments", "--days", "30"],
        ["report", "margins"],
        ["report", "margins", "--days", "30"],
        ["report", "stock-moves"],
        ["report", "stock-moves", "--days", "30"],
        ["report", "stock-moves", "--until", "2026-06-30"],
    ],
)
def test_the_reports_run_from_the_parser(env, argv: list[str], capsys) -> None:
    """Not just the service: the argv a user types has to reach the command."""
    assert main(["init"]) == 0
    capsys.readouterr()
    assert main(argv) == 0
    assert capsys.readouterr().out.strip()


def documented_flags() -> list[tuple[tuple[str, ...], str]]:
    """Every command and flag the reference tables promise, as written."""
    text = (Path(__file__).resolve().parent.parent / "docs" / "command-reference.md").read_text(
        encoding="utf-8"
    )
    found: list[tuple[tuple[str, ...], str]] = []
    for line in text.splitlines():
        if not line.startswith("| `"):
            continue
        cell = line.split("`")[1]
        words: list[str] = []
        for raw in cell.split():
            token = raw.strip("[](),.;")
            if token.startswith("--"):
                found.append((tuple(words), token.split("=")[0]))
                continue
            if not token or token.isupper() or token in {"fieldmark", "|"}:
                continue
            if token.islower():
                words.append(token)
    return found


def test_every_flag_the_reference_documents_exists() -> None:
    """A flag in the table that the parser does not know is a promise broken.

    The tables are what a person reads before typing, so a flag that was
    renamed in the code and not in the page sends them to an error message.
    """
    from fieldmark.cli.main import cli

    missing: list[str] = []
    for words, flag in documented_flags():
        node: object = cli
        for word in words:
            commands = getattr(node, "commands", {})
            if word not in commands:
                node = None
                break
            node = commands[word]
        if node is None:
            continue
        opts = {opt for param in getattr(node, "params", []) for opt in param.opts}
        if flag not in opts and flag not in {"--help", "--db", "--actor", "--json"}:
            missing.append(f"{' '.join(words)} {flag}")
    assert missing == [], f"flags the reference names that the parser does not: {missing}"


def test_the_flag_reader_reads_the_bracketed_flags_too() -> None:
    """A guard on the guard: optional flags are the ones that go missing."""
    found = documented_flags()
    assert (("export", "payments"), "--customer") in found
    assert (("export", "refunds"), "--customer") in found
    assert (("report", "payments"), "--method") in found
