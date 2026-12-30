"""The hours on a job, and what they are worth."""

from __future__ import annotations

from dataclasses import asdict

import click

from fieldmark.cli.context import CliContext
from fieldmark.cli.options import parse_moment
from fieldmark.cli.output import emit_record
from fieldmark.cli.resolve import technician as resolve_technician
from fieldmark.cli.resolve import workorder as resolve_workorder
from fieldmark.cli.workorder import group
from fieldmark.domain.workorder_labour import WorkOrderLabour
from fieldmark.money import format_money, parse_cents


@group.command("hours")
@click.argument("reference")
@click.option("--technician", "technician_reference", required=True, help="Technician id or code.")
@click.option("--from", "started", required=True, help="Start, ISO 8601 with offset.")
@click.option("--to", "ended", required=True, help="End, ISO 8601 with offset.")
@click.option("--rate", required=True, help="Charge-out rate per hour, for example 85.00.")
@click.option(
    "--unbillable", is_flag=True, default=False, help="Record the time but do not bill it."
)
@click.option("--note", default=None)
@click.pass_obj
def hours(
    context: CliContext,
    reference: str,
    technician_reference: str,
    started: str,
    ended: str,
    rate: str,
    unbillable: bool,
    note: str | None,
) -> int:
    """Record hours a technician spent on a job."""
    store = context.store(write=True)
    job = resolve_workorder(store, reference)
    technician = resolve_technician(store, technician_reference)
    entry = WorkOrderLabour(store).add(
        job.id,
        technician_id=technician.id,
        started_at=parse_moment(started),
        ended_at=parse_moment(ended),
        rate_cents=parse_cents(rate, field="rate"),
        billable=not unbillable,
        note=note,
    )
    sentence = f"{entry.minutes} minutes recorded on {job.code}"
    emit_record(context, data=asdict(entry), sentence=sentence)
    return 0


@group.command("value")
@click.argument("reference")
@click.pass_obj
def value(context: CliContext, reference: str) -> int:
    """What the billable hours on a job come to."""
    store = context.store()
    job = resolve_workorder(store, reference)
    total = WorkOrderLabour(store).value_cents(job.id)
    emit_record(
        context,
        data={"work_order": job.code, "labour_value_cents": total},
        sentence=f"{job.code} labour is worth {format_money(total)}",
    )
    return 0
