"""A money move and the status it leaves are one write, whatever stops between them.

Every case stops the program just before the last write of a command and then
compares the whole file with what it held before. The second half opens a book an
earlier release left half written, and shows the next change putting it right.
"""

from __future__ import annotations

import sqlite3
from contextlib import closing

import pytest

from fieldmark.db.store import Store
from tests.test_desk_billing import bill, contract, desk, job

__all__ = ["desk"]

STATUS = "UPDATE invoices SET status"
TODAY = "2026-01-12"
REFUND = f"invoice refund IJJ --amount 50 --on {TODAY} --method cash --reason returned"


class Stopped(BaseException):
    """The machine went off: nothing in the program catches this."""


def written(path) -> list[str]:
    with closing(sqlite3.connect(path)) as book:
        return list(book.iterdump())


def ask(path, sql, *values):
    with closing(sqlite3.connect(path)) as book, book:
        return book.execute(sql, values).fetchall()


def statuses(path):
    return dict(ask(path, "SELECT number, status FROM invoices"))


def status_notes(path):
    return ask(
        path,
        "SELECT i.number, a.actor, a.detail FROM audit_log a JOIN invoices i ON i.id=a.entity_id"
        " WHERE a.action='invoice.status_from_balance' ORDER BY i.number",
    )


@pytest.fixture
def book(desk, env):
    """Four sent bills: one paid, one credited in full, and two still open."""
    for position, code in enumerate(("JJ", "CC", "PP", "VV")):
        job(desk, code, hour=8 + 2 * position)
        bill(desk, code)
    desk(f"invoice pay IJJ --amount 321.30 --on {TODAY} --method cash")
    desk("invoice credit ICC --credit-number C1 --amount 321.30 --reason goodwill")
    assert statuses(env) == {"IJJ": "paid", "ICC": "paid", "IPP": "issued", "IVV": "issued"}
    return env


@pytest.mark.parametrize(
    ("line", "last_write"),
    [
        (REFUND, STATUS),
        (f"invoice pay IPP --amount 100 --on {TODAY} --method cash", STATUS),
        ("invoice credit IPP --credit-number C2 --amount 10 --reason goodwill", STATUS),
        ("invoice reverse-credit C1 --reason typo", STATUS),
        ("invoice reverse IJJ {payment} --reason typo", STATUS),
        ("workorder correct-part JJ {part} --quantity 3 --reason count", STATUS),
        ("invoice void IVV --reason duplicate", "UPDATE work_orders SET status='completed'"),
        ("stock count --part FAN --location WH --counted 1 --note lost", "stock.moved"),
    ],
    ids=["refund", "payment", "credit", "credit back", "cash back", "correction", "void", "stock"],
)
def test_a_stop_before_the_last_write_leaves_no_trace(desk, book, monkeypatch, line, last_write):
    [(payment,)] = ask(book, "SELECT id FROM payments")
    [(part,)] = ask(
        book,
        "SELECT r.id FROM part_reservations r JOIN work_orders w ON w.id=r.work_order_id"
        " WHERE w.code='JJ'",
    )
    line = line.format(payment=payment, part=part)
    before = written(book)
    reached = []
    execute, audit = Store.execute, Store.audit

    def stop(text):
        if text.startswith(last_write):
            reached.append(text)
            raise Stopped

    def stopping_execute(self, sql, params=()):
        stop(sql)
        return execute(self, sql, params)

    def stopping_audit(self, action, entity, entity_id, detail=None):
        stop(action)
        audit(self, action, entity, entity_id, detail)

    with monkeypatch.context() as patch:
        patch.setattr(Store, "execute", stopping_execute)
        patch.setattr(Store, "audit", stopping_audit)
        with pytest.raises(Stopped):
            desk(line)
    assert reached
    assert written(book) == before
    desk(line)
    assert written(book) != before


def half_write(path, number, status):
    """The file as 0.106.0 left it: the money is in, the status step never ran."""
    ask(path, "UPDATE invoices SET status=? WHERE number=?", status, number)
    ask(
        path,
        "DELETE FROM audit_log WHERE id=(SELECT max(id) FROM audit_log WHERE action IN"
        " ('invoice.status_from_balance', 'invoice.settled_by_credit'))",
    )


@pytest.mark.parametrize(
    ("line", "number", "left", "right"),
    [
        (REFUND, "IJJ", "paid", "part_paid"),
        (REFUND.replace("50", "321.30"), "IJJ", "paid", "issued"),
        (
            "invoice credit IPP --credit-number C2 --amount 321.30 --reason goodwill",
            "IPP",
            "issued",
            "paid",
        ),
    ],
    ids=["part refunded", "fully refunded", "credited in full"],
)
def test_the_next_change_puts_a_half_written_status_right(desk, book, line, number, left, right):
    desk(line)
    sound = statuses(book)
    assert sound[number] == right
    half_write(book, number, left)
    half = written(book)

    def still_open():
        listed = desk("invoice list --customer AA --open")["data"]
        return number in {row["number"] for row in listed}

    assert still_open() is (left != "paid")
    assert written(book) == half, "a report must not write"

    desk("customer add --code NEXT --name Next")

    assert statuses(book) == sound
    assert still_open() is (right != "paid")
    assert status_notes(book) == [(number, "dispatcher@example.com", f'{{"status": "{right}"}}')]
    desk("customer add --code LAST --name Last")
    assert len(status_notes(book)) == 1


def test_a_sound_book_is_left_alone(desk, book):
    """Every kind of bill a sound book holds, the ones the balance rule reads oddly included."""
    desk(REFUND)
    desk("invoice credit IPP --credit-number C2 --amount 10 --reason goodwill")
    desk("invoice void IVV --reason duplicate")
    desk("invoice workorder VV --number DRAFT")
    contract(desk)
    job(desk, "FREE", hour=16, quantity=0, extra="--asset PM --contract PM")
    assert bill(desk, "FREE")["total_cents"] == 0
    bills = ask(book, "SELECT * FROM invoices ORDER BY number")
    notes = status_notes(book)
    assert statuses(book) == {
        "IJJ": "part_paid",
        "ICC": "paid",
        "IPP": "part_paid",
        "IVV": "void",
        "DRAFT": "draft",
        "IFREE": "issued",
    }

    desk("customer add --code NEXT --name Next")

    assert ask(book, "SELECT * FROM invoices ORDER BY number") == bills
    assert status_notes(book) == notes
