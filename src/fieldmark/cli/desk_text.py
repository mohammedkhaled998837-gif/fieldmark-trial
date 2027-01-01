"""Clerk-facing text for job entries, adjustments and scheduled terms."""

from collections.abc import Mapping
from typing import Any

from fieldmark.db.store import Store
from fieldmark.domain.inventory import InventoryRepository
from fieldmark.domain.technicians import TechnicianRepository
from fieldmark.money import format_money


def entry_text(store: Store, item: Mapping[str, Any]) -> str:
    if "technician_id" in item:
        code = TechnicianRepository(store).get(item["technician_id"]).code
        hours = item["minutes"] / 60
        rate = format_money(item["rate_cents"])
        flag = "yes" if item["billable"] else "no"
        return (
            f"{item['id']}  Technician {code}  {item['started_at']} to {item['ended_at']}  "
            f"{hours:g} hours  Rate {rate}/hour  Billable {flag}"
        )
    stock = InventoryRepository(store)
    sku = stock.get(item["part_id"]).sku
    location = stock.location(item["location_id"]).code
    return (
        f"{item['id']}  Part {sku}  Location {location}  "
        f"Quantity {item['quantity']}  {item['status']}"
    )


def change_text(store: Store, change: Mapping[str, Any]) -> str:
    amount = change["amount_cents"]
    tax = change["tax_cents"]
    lines = [
        f"Correction {change['day']} by {change['actor']}  Reason {change['reason']}",
        "Before  " + entry_text(store, change["previous"]),
        "After   " + entry_text(store, change["replacement"]),
        f"Amount {format_money(amount)}  Tax {format_money(tax)}  "
        f"Total {format_money(amount + tax)}",
    ]
    if change.get("notice"):
        lines.append(change["notice"])
    if change.get("invoice"):
        lines.append(
            f"Current balance on {change['invoice']}  "
            f"Owed {format_money(change['outstanding_cents'])}  "
            f"Held {format_money(change['held_cents'])}"
        )
    else:
        lines.append("Unbilled")
    return "\n".join(lines)


def next_term(store: Store, subject: str, kind: str) -> dict[str, Any]:
    row = store.query_one(
        """SELECT cents,starts_on FROM price_history WHERE subject=? AND kind=?
        AND starts_on>? ORDER BY starts_on LIMIT 1""",
        (subject, kind, store.today().isoformat()),
    )
    if not row:
        return {}
    return {"next_price_cents": row.integer("cents"), "next_from": row.text("starts_on")}


def future_text(term: Mapping[str, Any]) -> str:
    if not term:
        return "-"
    return f"{format_money(term['next_price_cents'])} from {term['next_from']}"


def warn_cover(store: Store, code: str) -> None:
    """Keep the warning visible alongside both tables and structured output."""
    import click

    if store.count(
        "SELECT count(*) FROM work_orders WHERE code=? AND contract_id IS NOT NULL "
        "AND asset_id IS NULL",
        (code,),
    ):
        click.echo(
            f"{code} has no asset. Contract cover does not apply. "
            f"Use workorder set-asset {code} --asset CODE before billing.",
            err=True,
        )


def warn_quote(store: Store, job: str, number: str, tax_rate: str) -> None:
    """Hours and parts were billed although the customer accepted a price."""
    import click

    from fieldmark.domain.quotes import Quotes
    from fieldmark.money import parse_basis_points

    taxed = parse_basis_points(tax_rate, field="tax_rate") > 0
    rate = f" --tax-rate {tax_rate}" if taxed else ""
    for quote in Quotes(store).listing(status="accepted"):
        if quote.work_order_id == job:
            click.echo(
                f"The customer accepted {format_money(Quotes(store).total_cents(quote.id))} before "
                f"tax on quote {quote.number}. {number} bills hours and parts instead. For the "
                f"agreed price use invoice void {number} --reason TEXT then "
                f"invoice from-quote {quote.number} --number NEW-{number}{rate}",
                err=True,
            )
