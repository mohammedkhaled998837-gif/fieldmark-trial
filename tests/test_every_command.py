"""Every command the parser offers is asked once, and has to answer.

The other CLI tests know which command they are testing, so a command nobody
wrote a test for is a command nobody runs. This one reads the parser instead:
it walks every leaf, builds the shortest legal argument list from the command's
own declared parameters, runs it on a settled database, and asks for an answer -
an exit code and a message. A traceback is not an answer: it is a command that
was never run from the top before it shipped.
"""

from __future__ import annotations

from itertools import count
from pathlib import Path

import click
import pytest

#: The statuses this program means to leave behind: yes, no, and "that input
#: makes no sense". Anything else is a crash wearing a number.
LEGAL_STATUSES = {0, 1, 2}

#: Every path parameter gets a file of its own. A shared name let one
#: command's output stand in for another's input, and since a writer now
#: refuses to replace a file, the order the walk happened to run in decided
#: what an import was handed.
_files = count()


def leaves(
    group: click.Group, prefix: tuple[str, ...] = ()
) -> list[tuple[tuple[str, ...], click.Command]]:
    """Every command under ``group`` that is not itself a group."""
    found: list[tuple[tuple[str, ...], click.Command]] = []
    for name, command in group.commands.items():
        path = (*prefix, name)
        if isinstance(command, click.Group):
            found.extend(leaves(command, path))
        else:
            found.append((path, command))
    return found


def value_for(param: click.Parameter, where: Path) -> str:
    """A value that could satisfy this parameter, whatever kind it is."""
    kind = param.type
    if isinstance(kind, click.Choice):
        return str(kind.choices[0])
    if isinstance(kind, click.Path):
        return str(where / f"out-{next(_files)}.txt")
    if kind is click.INT or getattr(kind, "name", "") == "integer":
        return "1"
    if kind is click.FLOAT or getattr(kind, "name", "") == "float":
        return "1.0"
    return "X"


def minimal_argv(command: click.Command, where: Path) -> list[str]:
    """The shortest argument list the command says it will accept."""
    argv: list[str] = []
    for param in command.params:
        if not param.required:
            continue
        if isinstance(param, click.Argument):
            argv.append(value_for(param, where))
        else:
            argv.extend([param.opts[0], value_for(param, where)])
    return argv


def test_the_workorder_group_kept_every_command_it_had() -> None:
    """Splitting a module must not lose a command: the names are the contract."""
    from fieldmark.cli.workorder import group

    assert set(group.commands) == {
        "open",
        "list",
        "show",
        "schedule",
        "start",
        "hold",
        "resume",
        "complete",
        "cancel",
        "reopen",
        "hours",
        "entries",
        "correct-hours",
        "correct-part",
        "set-asset",
        "value",
        "follow-up",
    }


def test_the_stock_group_kept_every_command_it_had() -> None:
    """The same guard for the second split: the names are the contract."""
    from fieldmark.cli.stock import group

    assert set(group.commands) == {
        "add-part",
        "release",
        "reprice",
        "parts",
        "retire",
        "add-location",
        "receive",
        "receipts",
        "correct-receipt",
        "adjust",
        "transfer",
        "reserve",
        "issue",
        "count",
        "valuation",
        "reorder",
    }


def test_the_contract_group_kept_every_command_it_had() -> None:
    """The third split, held by the same rule: no command may go missing."""
    from fieldmark.cli.contract import group

    assert set(group.commands) == {
        "add",
        "list",
        "show",
        "sla-set",
        "reprice",
        "cover",
        "activate",
        "suspend",
        "resume",
        "cancel",
        "expire",
        "renew",
        "periods",
    }


def test_the_purchase_group_kept_every_command_it_had() -> None:
    """The fourth split, held by the same rule."""
    from fieldmark.cli.purchase import group

    assert set(group.commands) == {
        "add-supplier",
        "suppliers",
        "raise",
        "orders",
        "send",
        "receive",
        "cancel",
        "suggest",
        "set-supplier",
        "show",
    }


def test_the_report_group_kept_every_command_it_had() -> None:
    """The report modules were split and merged before; the names are the line."""
    from fieldmark.cli.report import group

    names = set(group.commands)
    for expected in (
        "aged",
        "quotes",
        "statement",
        "revenue",
        "tax",
        "credits",
        "payments",
        "margins",
        "profitability",
        "margin",
        "stock-moves",
        "stock-value",
    ):
        assert expected in names, f"{expected} went missing from report"


def test_the_parser_offers_commands_to_check() -> None:
    """A guard on the guard: the walk has to find the surface it claims to."""
    from fieldmark.cli.main import cli

    found = leaves(cli)
    assert len(found) > 80
    assert ("report", "revenue") in [path for path, _ in found]
    assert ("invoice", "reverse") in [path for path, _ in found]
    assert ("invoice", "reverse-credit") in [path for path, _ in found]


def walk(argv_for, capsys) -> list[str]:
    """Run every leaf once and report the ones that did not answer.

    ``argv_for`` builds the argument list for a command, so the same walk can be
    asked with placeholder values and again with references a seeded book can
    resolve. A traceback, a status the program never means, or silence are all
    failures.
    """
    from fieldmark.cli.main import cli, main

    failures: list[str] = []
    for path, command in leaves(cli):
        argv = [*path, *argv_for(command)]
        try:
            status = main(argv)
        except Exception as error:
            failures.append(f"{' '.join(path)} raised {type(error).__name__}: {error}")
            continue
        printed = capsys.readouterr()
        if status not in LEGAL_STATUSES:
            failures.append(f"{' '.join(path)} left status {status}")
        if not (printed.out.strip() or printed.err.strip()):
            failures.append(f"{' '.join(path)} said nothing at all")
    return failures


def test_every_command_answers_on_a_settled_database(env, tmp_path, capsys) -> None:
    """One pass over the whole surface: no traceback, a legal status, a message."""
    from fieldmark.cli.main import main

    assert main(["init"]) == 0
    capsys.readouterr()
    assert walk(lambda command: minimal_argv(command, tmp_path), capsys) == []


@pytest.mark.parametrize("argv", [("--help",), ("report", "--help"), ("invoice", "--help")])
def test_the_help_pages_are_answers_too(env, argv: tuple[str, ...], capsys) -> None:
    """A group whose help cannot render is a group nobody can read."""
    from fieldmark.cli.main import main

    assert main(["init"]) == 0
    capsys.readouterr()
    assert main(list(argv)) == 0
    assert "Usage" in capsys.readouterr().out


#: A reference a command can resolve on a settled book, by the name the command
#: gives its parameter. Anything not named here falls back to the placeholder.
REFERENCES = {
    "customer_reference": "ACME",
    "customer": "ACME",
    "site_reference": "HQ",
    "asset_reference": "CH-1",
    "contract_reference": "PM-1",
    "technician_reference": "T-01",
    "part_reference": "FILT-1",
    "sku": "FILT-1",
    "location_reference": "WH-1",
    "supplier_reference": "SUP-1",
    "reference": "WO-1",
    "number": "INV-1",
    "quote_reference": "QT-1",
    "credit_reference": "CN-1",
    "invoice_reference": "INV-1",
    "code": "XX-1",
    "name": "Example",
    "summary": "Example job",
    "reason": "Because",
    "description": "Example",
    "email": "example@example.com",
    "text": "Example",
    "day_text": "2026-03-02",
    "starting_text": "2026-03-02",
    "until_text": "2026-12-31",
    "reported": "2026-03-02T09:00:00Z",
    "at": "2026-03-02T09:00:00Z",
}


def seeded_argv(command: click.Command, where: Path) -> list[str]:
    """The shortest legal argument list, with references a book can resolve."""
    argv: list[str] = []
    for param in command.params:
        if not param.required:
            continue
        name = param.name or ""
        value = REFERENCES.get(name, value_for(param, where))
        if isinstance(param, click.Argument):
            argv.append(value)
        else:
            argv.extend([param.opts[0], value])
    return argv


def test_every_command_answers_on_a_seeded_book(env, tmp_path, capsys, seeded_book) -> None:
    """The same walk with references that resolve, so the domain runs too."""
    seeded_book()
    capsys.readouterr()
    assert walk(lambda command: seeded_argv(command, tmp_path), capsys) == []


def test_every_command_that_answers_in_json_answers_once(env, tmp_path, capsys) -> None:
    """One command, one document. Two in a row is not JSON to any reader.

    Nineteen commands printed a table and then a total, and each of the two was
    wrapped in its own envelope: the output parsed as far as the first document
    and then stopped. A script reading the total got an error instead.
    """
    import json

    from fieldmark.cli.main import main

    assert main(["init"]) == 0
    capsys.readouterr()
    broken: list[str] = []
    for path, command in leaves(main.__globals__["cli"]):
        argv = ["--json", *path, *minimal_argv(command, tmp_path)]
        try:
            status = main(argv)
        except Exception:  # noqa: S112 - a command that crashes is the other test's job
            continue
        out = capsys.readouterr().out
        if status != 0 or not out.strip():
            continue
        try:
            payload = json.loads(out)
        except json.JSONDecodeError:
            broken.append(" ".join(path))
            continue
        if not isinstance(payload, dict) or not payload.get("ok"):
            broken.append(" ".join(path))
    assert broken == [], f"more than one document: {', '.join(broken)}"


def test_no_command_leaves_a_sentence_hanging(env, tmp_path, capsys) -> None:
    """A sentence a command prints belongs in its document, named.

    The merge that made one document possible attached a stray sentence as an
    anonymous note. That is a place for prose to hide, so no command may need
    it: a summary is a field, and a figure is a total.
    """
    import json

    from fieldmark.cli.main import main

    assert main(["init"]) == 0
    capsys.readouterr()
    hanging: list[str] = []
    for path, command in leaves(main.__globals__["cli"]):
        argv = ["--json", *path, *minimal_argv(command, tmp_path)]
        try:
            status = main(argv)
        except Exception:  # noqa: S112 - a command that crashes is the other test's job
            continue
        out = capsys.readouterr().out
        if status != 0 or not out.strip():
            continue
        if "notes" in json.loads(out):
            hanging.append(" ".join(path))
    assert hanging == [], f"sentences outside the document: {', '.join(hanging)}"


def test_every_window_takes_a_positive_number_of_days() -> None:
    """A window of zero days is not a window, and it is not a traceback either.

    ``report payments --days 0`` raised a bare ValueError out of the command:
    the operator saw a stack trace instead of being told the number is wrong.
    """
    import click

    from fieldmark.cli.main import cli

    wrong: list[str] = []
    for path, command in leaves(cli):
        if path[0] not in {"report", "export"}:
            continue
        for param in command.params:
            if param.name not in {"days", "months"}:
                continue
            kind = param.type
            if not isinstance(kind, click.IntRange) or (kind.min or 0) < 1:
                wrong.append(" ".join(path))
    assert wrong == [], f"a window with no floor: {', '.join(wrong)}"


def test_a_window_of_no_days_is_refused_by_the_parser(env, capsys) -> None:
    """The refusal comes from the option, before any work is done."""
    from fieldmark.cli.main import main

    assert main(["init"]) == 0
    capsys.readouterr()
    assert main(["report", "payments", "--days", "0"]) == 2
    printed = capsys.readouterr()
    assert "0 is not in the range" in printed.err


def test_a_window_of_no_months_is_refused_too(env, capsys) -> None:
    """The month window has the same floor as the day window."""
    from fieldmark.cli.main import main

    assert main(["init"]) == 0
    capsys.readouterr()
    assert main(["report", "cash", "--months", "0"]) == 2
    assert "0 is not in the range" in capsys.readouterr().err


def test_a_bad_day_is_refused_in_the_same_words(env, capsys) -> None:
    """`report aged --until 2026-13-45` used to raise out of the command."""
    from fieldmark.cli.main import main

    assert main(["init"]) == 0
    capsys.readouterr()
    assert main(["report", "aged", "--until", "2026-13-45"]) == 2
    assert "a day is written as YYYY-MM-DD" in capsys.readouterr().err


def test_payment_terms_and_a_cadence_cannot_go_backwards(env, capsys) -> None:
    """A negative number of days is a term nobody can meet."""
    from fieldmark.cli.main import main

    assert main(["init"]) == 0
    assert main(["customer", "add", "--code", "NEG", "--name", "Neg Terms"]) == 0
    capsys.readouterr()
    assert main(["customer", "set-terms", "NEG", "--days", "-5"]) == 2
    assert "is not in the range" in capsys.readouterr().err
    assert main(["plan", "cadence", "--customer", "NEG", "--contract", "X", "--days", "-1"]) == 2
    assert "is not in the range" in capsys.readouterr().err


#: Values a person mistypes, and the names that take a day.
HOSTILE_NUMBERS = ("-1",)
DAY_PARAMETERS = ("until", "as_of", "on", "on_date", "issued", "reported", "at")


def test_no_command_raises_out_of_the_parser(env, tmp_path, capsys, seeded_book) -> None:
    """Whatever is handed to an option, the answer is a refusal, not a trace.

    `report aged --until 2026-13-45` and `report payments --days 0` both raised
    a bare ValueError out of the command, so the operator saw a stack trace. A
    walk over every option with a wrong value is how that class stays closed.
    """
    import click

    from fieldmark.cli.main import main

    seeded_book()
    capsys.readouterr()
    raised: list[str] = []
    for path, command in leaves(main.__globals__["cli"]):
        base = [*path, *seeded_argv(command, tmp_path)]
        for param in command.params:
            if param.required or not isinstance(param, click.Option):
                continue
            kind = param.type
            name = param.name or ""
            if isinstance(kind, click.IntRange) or getattr(kind, "name", "") == "integer":
                value = HOSTILE_NUMBERS[0]
            elif name in DAY_PARAMETERS or name.endswith(("_date", "_on")):
                value = "2026-13-45"
            else:
                continue
            try:
                main([*base, param.opts[0], value])
            except Exception as error:
                raised.append(f"{' '.join(path)} {param.opts[0]}={value}: {error}")
            capsys.readouterr()
    assert raised == [], f"raised instead of refusing: {raised}"


def test_every_command_answers_in_json_on_a_seeded_book(env, tmp_path, capsys, seeded_book) -> None:
    """An empty book parses whatever the shape is; a book with rows does not.

    Four reports serialised the row object itself, which is fine while the list
    is empty and a crash the moment there is one row to print. This is the same
    walk as the settled book, on a book that has something in every table.
    """
    import json

    from fieldmark.cli.main import main

    seeded_book()
    capsys.readouterr()
    broken: list[str] = []
    for path, command in leaves(main.__globals__["cli"]):
        argv = ["--json", *path, *seeded_argv(command, tmp_path)]
        try:
            status = main(argv)
        except Exception as error:
            broken.append(f"{' '.join(path)} raised {type(error).__name__}")
            capsys.readouterr()
            continue
        out = capsys.readouterr().out
        if status != 0 or not out.strip():
            continue
        try:
            json.loads(out)
        except json.JSONDecodeError:
            broken.append(f"{' '.join(path)} printed something that is not one document")
    assert broken == [], broken
