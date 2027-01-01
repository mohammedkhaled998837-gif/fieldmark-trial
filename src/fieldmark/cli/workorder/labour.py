"""The hours on a job, and what they are worth."""

from __future__ import annotations

from dataclasses import asdict

import click

from fieldmark.cli.context import CliContext
from fieldmark.cli.desk_text import change_text, entry_text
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
    from fieldmark.domain.billing import BillingService

    lines, _ = BillingService(store).job_lines(job)
    total = sum(line[4] for line in lines if line[0] == "labour")
    emit_record(
        context,
        data={"work_order": job.code, "labour_value_cents": total},
        sentence=f"{job.code} labour is worth {format_money(total)}",
    )
    return 0


@group.command("entries")
@click.argument("reference")
@click.pass_obj
def entries(context: CliContext, reference: str) -> int:
    """List the ids, current values and correction history of a job."""
    from fieldmark.domain.corrections import history
    from fieldmark.domain.inventory import InventoryRepository

    store = context.store()
    job = resolve_workorder(store, reference)
    data = {
        "hours": [asdict(e) for e in WorkOrderLabour(store).entries(job.id)],
        "parts": [asdict(e) for e in InventoryRepository(store).reservations_for(job.id)],
        "corrections": history(store, job=job.id),
    }
    lines = [entry_text(store, item) for item in data["hours"] + data["parts"]]
    lines.extend(change_text(store, item) for item in data["corrections"])
    emit_record(context, data=data, sentence="\n".join(lines) or "No entries")
    return 0


def _result(context: CliContext, data: dict[str, object]) -> int:
    sentence = change_text(context.store(), data)
    emit_record(context, data=data, sentence=sentence)
    return 0


@group.command("correct-hours")
@click.argument("reference")
@click.argument("entry")
@click.option("--from", "started")
@click.option("--to", "ended")
@click.option("--rate")
@click.option("--billable/--unbillable", default=None)
@click.option("--reason", required=True)
@click.pass_obj
def correct_hours(
    context: CliContext,
    reference: str,
    entry: str,
    started: str | None,
    ended: str | None,
    rate: str | None,
    billable: bool | None,
    reason: str,
) -> int:
    """Correct a recorded stint, keeping the first entry."""
    from fieldmark.domain.corrections import Corrections

    store = context.store(write=True)
    job = resolve_workorder(store, reference)
    return _result(
        context,
        Corrections(store, job.id).correct_hours(
            entry,
            start=parse_moment(started) if started is not None else None,
            end=parse_moment(ended) if ended is not None else None,
            rate=parse_cents(rate, field="rate") if rate is not None else None,
            billable=billable,
            reason=reason,
        ),
    )


@group.command("correct-part")
@click.argument("reference")
@click.argument("entry")
@click.option("--quantity", type=click.IntRange(min=0), required=True)
@click.option("--reason", required=True)
@click.pass_obj
def correct_part(
    context: CliContext, reference: str, entry: str, quantity: int, reason: str
) -> int:
    """Set the number fitted and move the difference on the original shelf."""
    from fieldmark.domain.corrections import Corrections

    store = context.store(write=True)
    job = resolve_workorder(store, reference)
    return _result(context, Corrections(store, job.id).correct_part(entry, quantity, reason))
