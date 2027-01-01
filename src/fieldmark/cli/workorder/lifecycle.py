"""Moving a job through its states."""

from __future__ import annotations

from dataclasses import asdict

import click

from fieldmark.cli.context import CliContext
from fieldmark.cli.desk_text import warn_cover
from fieldmark.cli.output import emit_record
from fieldmark.cli.resolve import workorder as resolve_workorder
from fieldmark.cli.workorder import group
from fieldmark.domain.workorder_lifecycle import WorkOrderLifecycle


def _move(context: CliContext, reference: str, action: str, note: str | None = None) -> int:
    """Run one lifecycle move and report where the job landed."""
    store = context.store(write=True)
    job = resolve_workorder(store, reference)
    lifecycle = WorkOrderLifecycle(store)
    moves = {
        "start": lambda: lifecycle.start(job.id),
        "resume": lambda: lifecycle.resume(job.id),
        "hold": lambda: lifecycle.hold(job.id, note or "on hold"),
        "complete": lambda: lifecycle.complete(job.id, note or ""),
        "cancel": lambda: lifecycle.cancel(job.id, note or "cancelled"),
        "reopen": lambda: lifecycle.reopen(job.id, reason=note or ""),
        "invoiced": lambda: lifecycle.mark_invoiced(job.id),
    }
    if action == "complete":
        warn_cover(store, job.code)
        for row in store.query_all(
            "SELECT id FROM part_reservations WHERE status='held' AND work_order_id=?", (job.id,)
        ):
            ref = row.text("id")
            click.echo(
                f"Still reserved and unbilled. Use stock release {ref} or "
                f"workorder reopen {reference} --reason fitting, then stock issue {ref} "
                f"and workorder complete {reference} --note fitted",
                err=True,
            )
    updated = moves[action]()
    emit_record(context, data=asdict(updated), sentence=f"{updated.code} is now {updated.status}")
    return 0


@group.command("start")
@click.argument("reference")
@click.pass_obj
def start(context: CliContext, reference: str) -> int:
    """Record the first attendance on a job."""
    return _move(context, reference, "start")


@group.command("hold")
@click.argument("reference")
@click.option("--reason", required=True, help="Why the job is paused.")
@click.pass_obj
def hold(context: CliContext, reference: str, reason: str) -> int:
    """Pause a job."""
    return _move(context, reference, "hold", reason)


@group.command("resume")
@click.argument("reference")
@click.pass_obj
def resume(context: CliContext, reference: str) -> int:
    """Carry on with a paused job."""
    return _move(context, reference, "resume")


@group.command("complete")
@click.argument("reference")
@click.option("--note", required=True, help="What was done.")
@click.pass_obj
def complete(context: CliContext, reference: str, note: str) -> int:
    """Close a job with a note saying what was done."""
    return _move(context, reference, "complete", note)


@group.command("cancel")
@click.argument("reference")
@click.option("--reason", required=True, help="Why the job is dropped.")
@click.pass_obj
def cancel(context: CliContext, reference: str, reason: str) -> int:
    """Drop a job."""
    return _move(context, reference, "cancel", reason)


@group.command("reopen")
@click.argument("reference")
@click.option("--reason", required=True, help="Why the job is coming back.")
@click.pass_obj
def reopen(context: CliContext, reference: str, reason: str) -> int:
    """Send a completed job back to the floor because the fix did not hold."""
    return _move(context, reference, "reopen", reason)
