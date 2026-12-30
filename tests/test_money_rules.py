"""Guards on the shape of the money rules, read from the source.

Four reports once counted a reversed credit note because each of them summed
the credit notes in its own query, and only some of them asked whether the note
still stood. The rules are one definition each now, and these tests read the
source to keep it that way: a new query that sums money has to read a rule
rather than write one, and the rules themselves may only be written out in the
modules that own them.
"""

from __future__ import annotations

from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
SOURCE = ROOT / "src" / "fieldmark"

#: Where each money rule is allowed to be written out in full: the SQL fragment
#: in ``billing_reads`` and its Python twin in ``credits``.
RULE_HOMES = {
    SOURCE / "domain" / "billing_reads.py",
    SOURCE / "domain" / "credits.py",
}

#: The words that mean a query read a rule instead of writing one again.
RULE_WORDS = ("live", "reversed_at", "settled", "balance", "not_void", "status")

WINDOW = 8


def _python_files() -> list[Path]:
    return sorted(SOURCE.rglob("*.py"))


def _places_mentioning(text: str, needle: str) -> list[tuple[int, str]]:
    """Each place ``needle`` appears, with the lines that follow it."""
    lines = text.splitlines()
    return [
        (number, "\n".join(lines[number - 1 : number + WINDOW]))
        for number, line in enumerate(lines, start=1)
        if needle in line
    ]


def test_no_module_sums_credit_notes_without_reading_a_rule() -> None:
    """A reversed note is not money on any day, so every sum has to exclude it."""
    offenders: list[str] = []
    for path in _python_files():
        if path in RULE_HOMES:
            continue
        for number, block in _places_mentioning(path.read_text(), "credit_notes"):
            if not any(word in block for word in ("sum(", "count(")):
                continue
            if not any(word in block for word in RULE_WORDS):
                offenders.append(f"{path.relative_to(ROOT)}:{number}")
    assert offenders == []


def test_no_module_sums_payments_without_reading_a_rule() -> None:
    """Money received counts the same way everywhere it is added up."""
    offenders: list[str] = []
    for path in _python_files():
        if path in RULE_HOMES:
            continue
        for number, block in _places_mentioning(path.read_text(), "sum(p.amount_cents)"):
            if not any(word in block for word in RULE_WORDS):
                offenders.append(f"{path.relative_to(ROOT)}:{number}")
    assert offenders == []


def test_the_invoice_status_rule_is_written_in_one_place() -> None:
    """The three statuses that count as money owed live in one string."""
    written_out = [
        str(path.relative_to(ROOT))
        for path in _python_files()
        if path not in RULE_HOMES
        and path.name != "schema_history.py"
        and "'issued', 'part_paid', 'paid'" in path.read_text()
    ]
    assert written_out == []


def test_the_void_rule_is_written_in_one_place() -> None:
    """A void invoice is out of the book, and the condition has one home."""
    written_out = [
        str(path.relative_to(ROOT))
        for path in _python_files()
        if path not in RULE_HOMES and "status <> 'void'" in path.read_text()
    ]
    assert written_out == []
