"""Formatting for the two output modes: aligned text, and JSON envelopes."""

from __future__ import annotations

import json
from collections.abc import Callable, Sequence
from dataclasses import asdict
from typing import Any, Protocol, TypeVar, cast

import click

from fieldmark.errors import FieldmarkError


class Mode(Protocol):
    """Anything that knows whether the caller asked for JSON."""

    @property
    def json_output(self) -> bool: ...


class _DocumentBuffer:
    """The documents one command has produced but not written yet.

    One command answers once, so a report that prints a table and then a total
    is one document and not two, and a script that reads the output can parse
    all of it.
    """

    def __init__(self) -> None:
        self.pending: list[dict[str, object]] = []
        self.collecting = False

    def start(self) -> None:
        """Begin collecting the documents this command produces."""
        self.pending.clear()
        self.collecting = True

    def add(self, payload: dict[str, object]) -> bool:
        """Hold one document, and say whether it was held rather than written."""
        if not self.collecting:
            return False
        self.pending.append(payload)
        return True

    def finish(self) -> None:
        """Write what the command produced, as one parseable document.

        A command answers once. A report that lists rows and then prints a
        sentence about them is one answer, so the sentence becomes a note on
        the document rather than a second document after it: two JSON documents
        in a row parse as neither.
        """
        self.collecting = False
        pending, self.pending = list(self.pending), []
        if not pending:
            return
        payload = pending[0] if len(pending) == 1 else _merge(pending)
        click.echo(json.dumps(payload, indent=2, sort_keys=True, ensure_ascii=False))


def _merge(pending: list[dict[str, object]]) -> dict[str, object]:
    """Fold the documents one command produced into the single answer it gave.

    The rows it listed are the data; every sentence it printed about them is a
    note, in the order the operator would have read them.
    """
    merged: dict[str, object] = {"ok": True}
    listed = [payload["data"] for payload in pending if isinstance(payload.get("data"), list)]
    if listed:
        merged["data"] = listed[0]
        if len(listed) > 1:
            merged["more"] = listed[1:]
    notes = [payload["data"] for payload in pending if isinstance(payload.get("data"), str)]
    if notes:
        merged["notes"] = notes
    for payload in pending:
        for key, value in payload.items():
            if key not in {"ok", "data"}:
                merged.setdefault(key, value)
    return merged


#: The buffer for the command being run. One process runs one command.
DOCUMENTS = _DocumentBuffer()


def emit_json(payload: dict[str, object]) -> None:
    """Write one JSON document to stdout, or hold it until the command is done."""
    if DOCUMENTS.add(payload):
        return
    click.echo(json.dumps(payload, indent=2, sort_keys=True, ensure_ascii=False))


def start_document() -> None:
    """Begin collecting the documents one command produces."""
    DOCUMENTS.start()


def finish_document() -> None:
    """Write what the command produced, as one parseable document."""
    DOCUMENTS.finish()


def emit_error(error: FieldmarkError, *, json_output: bool) -> None:
    """Report a typed failure on stderr, in the mode the caller asked for."""
    if json_output:
        click.echo(
            json.dumps({"ok": False, "error": error.payload()}, indent=2, sort_keys=True),
            err=True,
        )
        return
    click.echo(f"{error.code}: {error.message}", err=True)


def emit_record(mode: Mode, *, data: object, sentence: str) -> None:
    """Report one changed record: its fields as JSON, or one sentence as text."""
    if mode.json_output:
        emit_json({"ok": True, "data": data})
    else:
        click.echo(sentence)


def emit_collection(
    mode: Mode,
    *,
    records: Sequence[object],
    headers: Sequence[str],
    rows: Sequence[Sequence[str]],
    empty: str,
) -> None:
    """Report a list of records: a JSON array, or an aligned table."""
    if mode.json_output:
        emit_json({"ok": True, "data": list(records)})
        return
    click.echo(render_table(headers, rows, empty=empty))


def emit_text(mode: Mode, text: str) -> None:
    """Report free-form output, wrapped in the envelope when JSON was asked for."""
    if mode.json_output:
        emit_json({"ok": True, "data": text})
        return
    click.echo(text)


def render_table(headers: Sequence[str], rows: Sequence[Sequence[str]], *, empty: str) -> str:
    """Render an aligned table, or one plain sentence when there is nothing."""
    if not rows:
        return empty
    widths = [len(header) for header in headers]
    for row in rows:
        for index, cell in enumerate(row):
            widths[index] = max(widths[index], len(cell))
    heading = "  ".join(
        header.ljust(widths[index]) for index, header in enumerate(headers)
    ).rstrip()
    lines = [heading]
    lines.append("  ".join("-" * width for width in widths))
    for row in rows:
        line = "  ".join(cell.ljust(widths[index]) for index, cell in enumerate(row)).rstrip()
        lines.append(line)
    return "\n".join(lines)


def render_record(record: dict[str, object]) -> str:
    """Render one record as aligned ``field  value`` lines."""
    if not record:
        return "no fields"
    width = max(len(name) for name in record)
    return "\n".join(f"{name.ljust(width)}  {value}" for name, value in record.items())


def emit_report(
    mode: Mode,
    items: Sequence[Item],
    headers: Sequence[str],
    cells: Callable[[Item], Sequence[str]],
    empty: str,
    *,
    totals: dict[str, object] | None = None,
    summary: str | None = None,
    records_as_dict: bool = True,
) -> None:
    """Report a list, the figures under it, and one sentence about it.

    A list of receipts is read for its total as much as its rows, so the total
    belongs in the JSON record and not only in the text under the table. The
    sentence is printed under the table in text mode and carried as ``summary``
    in the document, so a script reads the same thing a person reads.
    """
    if mode.json_output:
        payload: list[object] = (
            [asdict(cast(Any, item)) for item in items] if records_as_dict else list(items)
        )
        document: dict[str, object] = {"ok": True, "data": payload}
        if totals is not None:
            document["totals"] = totals
        if summary is not None:
            document["summary"] = summary
        emit_json(document)
        return
    click.echo(render_table(headers, [cells(item) for item in items], empty=empty))
    if summary is not None:
        click.echo(summary)


Item = TypeVar("Item")


def emit_table(
    mode: Mode,
    items: Sequence[Item],
    headers: Sequence[str],
    cells: Callable[[Item], Sequence[str]],
    empty: str,
    *,
    records_as_dict: bool = True,
) -> None:
    """Report a list as a table, or as JSON when the caller asked for it.

    ``cells`` turns one item into its row. ``records_as_dict`` says the JSON
    mode should carry the item's fields rather than the object itself.
    """
    if mode.json_output:
        payload: list[object] = (
            [asdict(cast(Any, item)) for item in items] if records_as_dict else list(items)
        )
        emit_json({"ok": True, "data": payload})
        return
    click.echo(render_table(headers, [cells(item) for item in items], empty=empty))


def emit_document(
    mode: Mode,
    record: object,
    sentence: str,
    lines: Sequence[Item],
    headers: Sequence[str],
    cells: Callable[[Item], Sequence[str]],
    total: str,
    empty: str,
) -> None:
    """Report a record that carries priced lines and a total.

    JSON carries the record with its lines and the total in one document, so a
    caller never has to stitch two commands together. Text prints the sentence,
    the table and the total, in that order.
    """
    if mode.json_output:
        body: dict[str, object] = asdict(cast(Any, record))
        body["lines"] = [asdict(cast(Any, line)) for line in lines]
        body["total"] = total
        emit_json({"ok": True, "data": body})
        return
    click.echo(sentence)
    emit_table(mode, lines, headers, cells, empty)
    click.echo(f"total {total}")
