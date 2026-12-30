"""Commands for booking visits onto technicians' days."""

from __future__ import annotations

from dataclasses import asdict, dataclass

import click

from fieldmark.cli.context import CliContext
from fieldmark.cli.options import parse_day, parse_moment
from fieldmark.cli.output import emit_record, emit_table
from fieldmark.cli.resolve import technician as resolve_technician
from fieldmark.cli.resolve import workorder as resolve_workorder
from fieldmark.domain.rota import Assignment, Rota

ASSIGNMENT_HEADERS = ("STARTS", "ENDS", "MINUTES", "JOB", "ID")
JOB_HEADERS = ("CODE", "PRIORITY", "STATUS", "REPORTED", "SUMMARY")
FREE_HEADERS = ("TECHNICIAN", "NAME", "MINUTES FREE")


def _emit_bookings(context: CliContext, bookings: list[Assignment], *, empty: str) -> None:
    """Show a list of bookings as a table or as JSON."""
    emit_table(
        context,
        bookings,
        ASSIGNMENT_HEADERS,
        lambda booking: (
            booking.starts_at,
            booking.ends_at,
            str(booking.minutes),
            booking.work_order_id,
            booking.id,
        ),
        empty,
    )


@click.group(name="rota")
def group() -> None:
    """Book visits onto technicians and read their days."""


@group.command("assign")
@click.option("--work-order", "work_order_reference", required=True, help="Job code or ID.")
@click.option("--technician", "technician_reference", required=True, help="Technician code or ID.")
@click.option("--at", "starts_at", required=True, help="When the visit starts, ISO 8601.")
@click.option("--minutes", type=int, required=True, help="How long the visit is expected to take.")
@click.pass_obj
def assign(
    context: CliContext,
    work_order_reference: str,
    technician_reference: str,
    starts_at: str,
    minutes: int,
) -> int:
    """Give a visit to a technician, refusing a clash or an overloaded day."""
    store = context.store(write=True)
    order = resolve_workorder(store, work_order_reference)
    technician = resolve_technician(store, technician_reference)
    booking = Rota(store).assign(
        order.id,
        technician_id=technician.id,
        starts_at=parse_moment(starts_at),
        minutes=minutes,
    )
    sentence = (
        f"{order.code} is booked with {technician.code} from {booking.starts_at}"
        f" for {booking.minutes} minutes"
    )
    emit_record(context, data=asdict(booking), sentence=sentence)
    return 0


@group.command("day")
@click.option("--technician", "technician_reference", required=True, help="Technician code or ID.")
@click.option("--date", "day_text", required=True, help="Day to show, YYYY-MM-DD.")
@click.pass_obj
def show_day(context: CliContext, technician_reference: str, day_text: str) -> int:
    """Show one technician's day, with what is left of it."""
    store = context.store()
    technician = resolve_technician(store, technician_reference)
    rota = Rota(store)
    day = parse_day(day_text)
    bookings = rota.day(technician.id, day)
    _emit_bookings(context, bookings, empty=f"{technician.code} has nothing booked on {day_text}")
    if not context.json_output:
        click.echo(f"{rota.free_minutes(technician.id, day)} minutes still free")
    return 0


@group.command("unassigned")
@click.pass_obj
def unassigned(context: CliContext) -> int:
    """List the open jobs nobody is booked for yet."""
    orders = Rota(context.store()).unassigned()
    emit_table(
        context,
        orders,
        JOB_HEADERS,
        lambda order: (
            order.code,
            order.priority,
            order.status,
            order.reported_at,
            order.summary,
        ),
        "every open job is booked",
    )
    return 0


@group.command("week")
@click.option("--technician", "technician_reference", required=True, help="Technician code or ID.")
@click.option(
    "--starting", "starting_text", required=True, help="First day of the week, YYYY-MM-DD."
)
@click.pass_obj
def show_week(context: CliContext, technician_reference: str, starting_text: str) -> int:
    """One technician's week, day by day."""
    store = context.store()
    technician = resolve_technician(store, technician_reference)
    starting = parse_day(starting_text, field="starting")
    bookings = Rota(store).week(technician.id, starting=starting)
    _emit_bookings(context, bookings, empty=f"{technician.code} has nothing booked in that week")
    return 0


@dataclass(frozen=True)
class FreeTechnician:
    """Someone with room left on the day, and how much."""

    code: str
    name: str
    minutes: int


@group.command("find")
@click.option("--date", "day_text", required=True, help="Day to look at, YYYY-MM-DD.")
@click.option("--minutes", type=int, required=True, help="How long the visit is expected to take.")
@click.pass_obj
def find(context: CliContext, day_text: str, minutes: int) -> int:
    """Technicians with room for a visit on that day, the most room first."""
    rota = Rota(context.store())
    day = parse_day(day_text)
    free = [
        FreeTechnician(code=technician.code, name=technician.name, minutes=spare)
        for technician, spare in rota.available(day, minutes=minutes)
    ]
    emit_table(
        context,
        free,
        FREE_HEADERS,
        lambda person: (person.code, person.name, str(person.minutes)),
        f"nobody has {minutes} minutes free on {day_text}",
    )
    return 0
