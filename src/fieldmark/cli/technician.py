"""Commands for the people who attend sites."""

from __future__ import annotations

from dataclasses import asdict

import click

from fieldmark.cli.context import CliContext
from fieldmark.cli.desk_text import future_text, next_term
from fieldmark.cli.output import emit_record, emit_table, render_record
from fieldmark.cli.resolve import technician as resolve_technician
from fieldmark.domain.technicians import TechnicianRepository
from fieldmark.money import format_money, parse_cents

HEADERS = ("CODE", "NAME", "REGION", "CAPACITY", "STATUS", "ID")


@click.group(name="technician")
def group() -> None:
    """Manage the people who do the work."""


@group.command("add")
@click.option("--code", required=True, help="Rota code, unique in the database.")
@click.option("--name", required=True, help="Full name.")
@click.option("--region", default=None, help="The area they usually work in.")
@click.option(
    "--capacity-minutes",
    type=int,
    default=480,
    show_default=True,
    help="Attendable minutes in a working day.",
)
@click.pass_obj
def add(
    context: CliContext, code: str, name: str, region: str | None, capacity_minutes: int
) -> int:
    """Add a technician to the rota."""
    created = TechnicianRepository(context.store(write=True)).create(
        code=code, name=name, home_region=region, daily_capacity_minutes=capacity_minutes
    )
    emit_record(context, data=asdict(created), sentence=f"added {created.code} ({created.id})")
    return 0


@group.command("list")
@click.pass_obj
def list_technicians(context: CliContext) -> int:
    """List the technicians who are on the rota."""
    technicians = TechnicianRepository(context.store()).list_active()
    emit_table(
        context,
        technicians,
        HEADERS,
        lambda item: (
            item.code,
            item.name,
            item.home_region or "-",
            str(item.daily_capacity_minutes),
            item.status,
            item.id,
        ),
        "no technicians on the rota",
    )
    return 0


@group.command("show")
@click.argument("reference")
@click.pass_obj
def show(context: CliContext, reference: str) -> int:
    """Show one technician with their skills and certificates."""
    store = context.store()
    found = resolve_technician(store, reference)
    repository = TechnicianRepository(store)
    skills = repository.skills(found.id)
    certificates = repository.certifications(found.id)
    if context.json_output:
        payload = dict(asdict(found))
        payload.update(next_term(store, found.id, "cost"))
        payload["skills"] = [asdict(skill) for skill in skills]
        payload["certifications"] = [asdict(certificate) for certificate in certificates]
        emit_record(context, data=payload, sentence="")
        return 0
    details = dict(asdict(found))
    details["cost rate"] = format_money(details.pop("cost_rate_cents"))
    click.echo(render_record(details))
    next_price = next_term(store, found.id, "cost")
    if next_price:
        click.echo("Next cost rate " + future_text(next_price))
    click.echo("")
    click.echo(
        "skills: " + (", ".join(f"{item.skill} ({item.level})" for item in skills) or "none")
    )
    click.echo(
        "certificates: "
        + (", ".join(f"{item.name} until {item.expires_on}" for item in certificates) or "none")
    )
    return 0


@group.command("skill")
@click.argument("reference")
@click.option("--skill", required=True, help="What they can do, for example refrigeration.")
@click.option("--level", type=int, required=True, help="From 1 to 5.")
@click.pass_obj
def set_skill(context: CliContext, reference: str, skill: str, level: int) -> int:
    """Record a skill."""
    store = context.store(write=True)
    found = resolve_technician(store, reference)
    recorded = TechnicianRepository(store).set_skill(found.id, skill=skill, level=level)
    sentence = f"{found.code} can do {recorded.skill} at level {recorded.level}"
    emit_record(context, data=asdict(recorded), sentence=sentence)
    return 0


@group.command("unskill")
@click.argument("reference")
@click.option("--skill", required=True, help="What they no longer do.")
@click.pass_obj
def unskill(context: CliContext, reference: str, skill: str) -> int:
    """Take a skill off a technician."""
    store = context.store(write=True)
    found = resolve_technician(store, reference)
    dropped = TechnicianRepository(store).remove_skill(found.id, skill=skill)
    sentence = f"{found.code} no longer records {dropped.skill}"
    emit_record(context, data=asdict(dropped), sentence=sentence)
    return 0


@group.command("certify")
@click.argument("reference")
@click.option("--name", required=True, help="What the certificate allows.")
@click.option("--issued", required=True, help="Issue date, YYYY-MM-DD.")
@click.option("--expires", required=True, help="Expiry date, YYYY-MM-DD.")
@click.option("--issuer", default=None, help="Who issued it.")
@click.pass_obj
def certify(
    context: CliContext, reference: str, name: str, issued: str, expires: str, issuer: str | None
) -> int:
    """Record a certificate, which only counts between its two dates."""
    store = context.store(write=True)
    found = resolve_technician(store, reference)
    recorded = TechnicianRepository(store).add_certification(
        found.id, name=name, issued_on=issued, expires_on=expires, issuer=issuer
    )
    sentence = f"{found.code} holds {recorded.name} until {recorded.expires_on}"
    emit_record(context, data=asdict(recorded), sentence=sentence)
    return 0


@group.command("status")
@click.argument("reference")
@click.option("--to", "status", required=True, type=click.Choice(("active", "inactive")))
@click.pass_obj
def change_status(context: CliContext, reference: str, status: str) -> int:
    """Take a technician off the rota, or put them back on it."""
    store = context.store(write=True)
    found = resolve_technician(store, reference)
    updated = TechnicianRepository(store).change_status(found.id, status)
    emit_record(context, data=asdict(updated), sentence=f"{updated.code} is now {updated.status}")
    return 0


@group.command("cost-rate")
@click.argument("reference")
@click.option(
    "--cost", required=True, help="What an hour of their time costs you, for example 32.50."
)
@click.option("--from", "from_day", default=None, help="First day at this cost, YYYY-MM-DD.")
@click.pass_obj
def set_cost_rate(context: CliContext, reference: str, cost: str, from_day: str | None) -> int:
    """Record what this technician's time costs, so margin can be worked out."""
    store = context.store(write=True)
    found = resolve_technician(store, reference)
    updated = TechnicianRepository(store).set_cost_rate(
        found.id, cost_rate_cents=parse_cents(cost, field="cost"), from_day=from_day
    )
    sentence = (
        f"{updated.code} costs {format_money(parse_cents(cost))} an hour from "
        f"{from_day or store.today()}"
    )
    emit_record(context, data=asdict(updated), sentence=sentence)
    return 0


@group.command("set-capacity")
@click.argument("reference")
@click.option("--minutes", type=int, required=True, help="Attendable minutes in a working day.")
@click.pass_obj
def set_capacity(context: CliContext, reference: str, minutes: int) -> int:
    """Change the room a technician has in a day."""
    store = context.store(write=True)
    found = resolve_technician(store, reference)
    changed = TechnicianRepository(store).set_daily_capacity(found.id, minutes=minutes)
    emit_record(
        context,
        data=asdict(changed),
        sentence=f"{changed.code} now has {changed.daily_capacity_minutes} minutes in a day",
    )
    return 0
