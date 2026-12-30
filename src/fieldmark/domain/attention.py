"""What needs a person's attention in the next few days.

Three different records can shout for the same reason: something falls due and
nobody has acted. This module gathers them into one list, soonest first, so a
dispatcher can read one screen in the morning instead of four reports.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import date, timedelta

from fieldmark.clock import day_bounds, local_day, parse_instant
from fieldmark.db.store import Store
from fieldmark.domain.reporting import overdue_invoices

KINDS = (
    "promise at risk",
    "visit due",
    "contract ending",
    "invoice overdue",
    "order overdue",
    "quote expiring",
    "certificate expiring",
    "warranty ending",
)


@dataclass(frozen=True)
class Item:
    """One thing that falls due, and what to do about it."""

    kind: str
    reference: str
    due_on: str
    days_left: int
    detail: str


class Attention:
    """Reads the book for everything that falls due inside a window."""

    def __init__(self, store: Store) -> None:
        self._store = store

    def _today(self) -> date:
        return local_day(self._store.clock.now(), self._store.zone)

    def promises(self, *, within_days: int) -> list[Item]:
        """Jobs whose resolution promise falls due inside the window."""
        today = self._today()
        horizon = today + timedelta(days=within_days)
        rows = self._store.query_all(
            "SELECT code, resolution_due_at, priority FROM work_orders"
            " WHERE status NOT IN ('completed', 'cancelled', 'invoiced')"
            " AND resolution_due_at IS NOT NULL"
            " AND resolution_due_at >= ? AND resolution_due_at < ?"
            " ORDER BY resolution_due_at",
            (day_bounds(today, self._store.zone)[0], day_bounds(horizon, self._store.zone)[1]),
        )
        return [
            Item(
                kind="promise at risk",
                reference=row.text("code"),
                due_on=due.isoformat(),
                days_left=(due - today).days,
                detail=f"{row.text('priority')} job not finished",
            )
            for row in rows
            for due in [local_day(parse_instant(row.text("resolution_due_at")), self._store.zone)]
        ]

    def visits(self, *, within_days: int) -> list[Item]:
        """Preventive visits falling due inside the window."""
        today = self._today()
        horizon = today + timedelta(days=within_days)
        rows = self._store.query_all(
            "SELECT w.code AS order_code, v.due_on, a.code AS asset_code"
            " FROM maintenance_visits v"
            " JOIN work_orders w ON w.id = v.work_order_id"
            " JOIN assets a ON a.id = v.asset_id"
            " WHERE v.due_on BETWEEN ? AND ?"
            " AND w.status NOT IN ('completed', 'cancelled', 'invoiced')"
            " ORDER BY v.due_on",
            (today.isoformat(), horizon.isoformat()),
        )
        return [
            Item(
                kind="visit due",
                reference=row.text("order_code"),
                due_on=row.text("due_on"),
                days_left=(date.fromisoformat(row.text("due_on")) - today).days,
                detail=f"preventive visit for {row.text('asset_code')}",
            )
            for row in rows
        ]

    def contracts(self, *, within_days: int) -> list[Item]:
        """Contracts reaching their end date inside the window."""
        today = self._today()
        horizon = today + timedelta(days=within_days)
        rows = self._store.query_all(
            "SELECT code, ends_on, auto_renew, notice_days FROM service_contracts"
            " WHERE status = 'active' AND ends_on BETWEEN ? AND ?"
            " ORDER BY ends_on",
            (today.isoformat(), horizon.isoformat()),
        )
        items: list[Item] = []
        for row in rows:
            ends_on = date.fromisoformat(row.text("ends_on"))
            notice = ends_on - timedelta(days=row.integer("notice_days"))
            renews = row.flag("auto_renew")
            items.append(
                Item(
                    kind="contract ending",
                    reference=row.text("code"),
                    due_on=row.text("ends_on"),
                    days_left=(ends_on - today).days,
                    detail=(
                        f"renews automatically; give notice by {notice.isoformat()}"
                        if renews
                        else f"ends without renewal; notice by {notice.isoformat()}"
                    ),
                )
            )
        return items

    def invoices(self) -> list[Item]:
        """Invoices already past their due date, however old."""
        items: list[Item] = []
        rows = self._store.query_all(
            "SELECT DISTINCT customer_id FROM invoices WHERE status IN ('issued', 'part_paid')"
        )
        for row in rows:
            for late in overdue_invoices(self._store, row.text("customer_id")):
                items.append(
                    Item(
                        kind="invoice overdue",
                        reference=late.number,
                        due_on=late.due_on,
                        days_left=-late.days_late,
                        detail=f"{late.days_late} days late",
                    )
                )
        return items

    def orders(self) -> list[Item]:
        """Orders that should have arrived by now, by the supplier's own lead time."""
        today = self._today()
        rows = self._store.query_all(
            "SELECT o.number, o.ordered_on, s.lead_days, s.code AS supplier_code"
            " FROM purchase_orders o JOIN suppliers s ON s.id = o.supplier_id"
            " WHERE o.status = 'ordered' AND o.ordered_on IS NOT NULL"
            " ORDER BY o.ordered_on"
        )
        items: list[Item] = []
        for row in rows:
            expected = date.fromisoformat(row.text("ordered_on")) + timedelta(
                days=row.integer("lead_days")
            )
            if expected >= today:
                continue
            items.append(
                Item(
                    kind="order overdue",
                    reference=row.text("number"),
                    due_on=expected.isoformat(),
                    days_left=(expected - today).days,
                    detail=f"expected from {row.text('supplier_code')}",
                )
            )
        return items

    def quotes(self, *, within_days: int) -> list[Item]:
        """Quotes that stop being good inside the window, still undecided."""
        today = self._today()
        horizon = today + timedelta(days=within_days)
        rows = self._store.query_all(
            "SELECT number, valid_until FROM quotes"
            " WHERE status IN ('draft', 'sent') AND valid_until IS NOT NULL"
            " AND valid_until BETWEEN ? AND ? ORDER BY valid_until",
            (today.isoformat(), horizon.isoformat()),
        )
        return [
            Item(
                kind="quote expiring",
                reference=row.text("number"),
                due_on=row.text("valid_until"),
                days_left=(date.fromisoformat(row.text("valid_until")) - today).days,
                detail="still waiting for a decision",
            )
            for row in rows
        ]

    def certificates(self, *, within_days: int) -> list[Item]:
        """Certificates that run out inside the window, and any already lapsed."""
        today = self._today()
        horizon = today + timedelta(days=within_days)
        rows = self._store.query_all(
            "SELECT t.code AS technician_code, c.name AS certificate, c.expires_on"
            " FROM technician_certifications c JOIN technicians t ON t.id = c.technician_id"
            " WHERE c.expires_on <= ? ORDER BY c.expires_on",
            (horizon.isoformat(),),
        )
        return [
            Item(
                kind="certificate expiring",
                reference=row.text("technician_code"),
                due_on=row.text("expires_on"),
                days_left=(date.fromisoformat(row.text("expires_on")) - today).days,
                detail=f"{row.text('certificate')} runs out",
            )
            for row in rows
        ]

    def warranties(self, *, within_days: int) -> list[Item]:
        """Equipment whose warranty runs out inside the window."""
        today = self._today()
        horizon = today + timedelta(days=within_days)
        rows = self._store.query_all(
            "SELECT code, name, warranty_until FROM assets"
            " WHERE status = 'in_service' AND warranty_until IS NOT NULL"
            " AND warranty_until BETWEEN ? AND ? ORDER BY warranty_until",
            (today.isoformat(), horizon.isoformat()),
        )
        return [
            Item(
                kind="warranty ending",
                reference=row.text("code"),
                due_on=row.text("warranty_until"),
                days_left=(date.fromisoformat(row.text("warranty_until")) - today).days,
                detail=f"cover ends on {row.text('name')}",
            )
            for row in rows
        ]

    def list(self, *, within_days: int) -> list[Item]:
        """Everything that falls due, soonest first."""
        items = [
            *self.promises(within_days=within_days),
            *self.visits(within_days=within_days),
            *self.contracts(within_days=within_days),
            *self.invoices(),
            *self.orders(),
            *self.quotes(within_days=within_days),
            *self.certificates(within_days=within_days),
            *self.warranties(within_days=within_days),
        ]
        return sorted(items, key=lambda item: (item.days_left, item.kind, item.reference))
