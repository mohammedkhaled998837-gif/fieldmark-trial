"""Opening a job, listing jobs, and the visit that follows one."""

from __future__ import annotations

from dataclasses import asdict

import click

from fieldmark.cli.context import CliContext
from fieldmark.cli.desk_text import warn_cover
from fieldmark.cli.options import customer_option, parse_moment, site_option
from fieldmark.cli.output import emit_record, emit_table, render_record, render_table
from fieldmark.cli.resolve import asset as resolve_asset
from fieldmark.cli.resolve import contract as resolve_contract
from fieldmark.cli.resolve import customer as resolve_customer
from fieldmark.cli.resolve import site as resolve_site
from fieldmark.cli.resolve import technician as resolve_technician
from fieldmark.cli.resolve import workorder as resolve_workorder
from fieldmark.cli.workorder import group
from fieldmark.domain.workorder_labour import WorkOrderLabour
from fieldmark.domain.workorder_lifecycle import WorkOrderLifecycle
from fieldmark.domain.workorders import KINDS, PRIORITIES, WorkOrderRepository

HEADERS = ("CODE", "KIND", "PRIORITY", "STATUS", "SUMMARY", "REPORTED", "ID")


@group.command("open")
@customer_option()
@site_option()
@click.option("--code", required=True, help="Work order code, unique in the database.")
@click.option("--kind", required=True, type=click.Choice(KINDS))
@click.option("--priority", required=True, type=click.Choice(PRIORITIES))
@click.option("--summary", required=True, help="One line describing the job.")
@click.option("--description", default=None, help="What was reported, in the reporter's words.")
@click.option("--asset", "asset_reference", default=None, help="Asset id or tag.")
@click.option("--contract", "contract_reference", default=None, help="Contract id or code.")
@click.option("--reported", default=None, help="When it was reported, ISO 8601 with offset.")
@click.pass_obj
def open_job(
    context: CliContext,
    customer_reference: str,
    site_reference: str,
    code: str,
    kind: str,
    priority: str,
    summary: str,
    description: str | None,
    asset_reference: str | None,
    contract_reference: str | None,
    reported: str | None,
) -> int:
    """Open a job, and attach the promises that cover it."""
    store = context.store(write=True)
    account = resolve_customer(store, customer_reference)
    location = resolve_site(store, account.id, site_reference)
    asset_id = None
    if asset_reference is not None:
        asset_id = resolve_asset(store, location.id, asset_reference).id
    contract_id = None
    if contract_reference is not None:
        contract_id = resolve_contract(store, account.id, contract_reference).id
    created = WorkOrderRepository(store).create(
        code=code,
        customer_id=account.id,
        site_id=location.id,
        kind=kind,
        priority=priority,
        summary=summary,
        description=description,
        asset_id=asset_id,
        contract_id=contract_id,
        reported_at=parse_moment(reported) if reported else None,
    )
    warn_cover(store, created.code)
    sentence = f"opened {created.code} ({created.id}) as {created.status}"
    emit_record(context, data=asdict(created), sentence=sentence)
    return 0


@group.command("set-asset")
@click.argument("reference")
@click.option("--asset", required=True, help="Equipment code at this site.")
@click.pass_obj
def set_asset(context: CliContext, reference: str, asset: str) -> int:
    """Attach or correct a job's equipment before billing."""
    store = context.store(write=True)
    job = resolve_workorder(store, reference)
    equipment = resolve_asset(store, job.site_id, asset)
    updated = WorkOrderRepository(store).set_asset(job.id, equipment.id)
    emit_record(context, data=asdict(updated), sentence=f"{job.code} now covers {equipment.code}")
    return 0


@group.command("list")
@customer_option()
@click.option("--site", "site_reference", default=None, help="Site id or code.")
@click.pass_obj
def list_jobs(context: CliContext, customer_reference: str, site_reference: str | None) -> int:
    """List jobs for an account, or for one of its sites."""
    store = context.store()
    account = resolve_customer(store, customer_reference)
    repository = WorkOrderRepository(store)
    if site_reference is None:
        jobs = [job for job in repository.list_open() if job.customer_id == account.id]
        empty = f"{account.code} has no open jobs"
    else:
        location = resolve_site(store, account.id, site_reference)
        jobs = repository.list_for_site(location.id)
        empty = f"{location.code} has no jobs yet"
    emit_table(
        context,
        jobs,
        HEADERS,
        lambda job: (
            job.code,
            job.kind,
            job.priority,
            job.status,
            job.summary,
            job.reported_at,
            job.id,
        ),
        empty,
    )
    return 0


@group.command("show")
@click.argument("reference")
@click.pass_obj
def show(context: CliContext, reference: str) -> int:
    """Show one job, its promises and its hours."""
    store = context.store()
    job = resolve_workorder(store, reference)
    labour = WorkOrderLabour(store).entries(job.id)
    state = WorkOrderLifecycle(store).sla_state(job.id)
    if context.json_output:
        payload = dict(asdict(job))
        payload["labour"] = [asdict(entry) for entry in labour]
        payload["sla"] = {
            "response": state.response.state,
            "response_late_minutes": state.response.late_minutes,
            "resolution": state.resolution.state,
            "resolution_late_minutes": state.resolution.late_minutes,
        }
        emit_record(context, data=payload, sentence="")
        return 0
    click.echo(render_record(dict(asdict(job))))
    click.echo("")
    click.echo(
        render_table(
            ("TECHNICIAN", "FROM", "TO", "MINUTES", "BILLABLE"),
            [
                (
                    entry.technician_id,
                    entry.started_at,
                    entry.ended_at,
                    str(entry.minutes),
                    "yes" if entry.billable else "no",
                )
                for entry in labour
            ],
            empty="no hours booked",
        )
    )
    click.echo("")
    click.echo(f"promises: response {state.response.state}, resolution {state.resolution.state}")
    return 0


@group.command("schedule")
@click.argument("reference")
@click.option("--technician", "technician_reference", required=True, help="Technician id or code.")
@click.option("--at", "scheduled_for", required=True, help="When to attend, ISO 8601 with offset.")
@click.pass_obj
def schedule(
    context: CliContext, reference: str, technician_reference: str, scheduled_for: str
) -> int:
    """Book a technician for a job."""
    store = context.store(write=True)
    job = resolve_workorder(store, reference)
    technician = resolve_technician(store, technician_reference)
    updated = WorkOrderLifecycle(store).schedule(
        job.id, technician_id=technician.id, scheduled_for=parse_moment(scheduled_for)
    )
    sentence = f"{updated.code} is scheduled for {updated.scheduled_for}"
    emit_record(context, data=asdict(updated), sentence=sentence)
    return 0


@group.command("follow-up")
@click.argument("reference")
@click.option("--code", "code", default=None, help="Code for the new job. Defaults to REF-2.")
@click.option("--summary", default=None, help="What the return visit is for.")
@click.option("--technician", "technician_reference", default=None, help="Who attends it.")
@click.option("--at", "scheduled_for", default=None, help="When to attend, ISO 8601 with offset.")
@click.pass_obj
def follow_up(
    context: CliContext,
    reference: str,
    code: str | None,
    summary: str | None,
    technician_reference: str | None,
    scheduled_for: str | None,
) -> int:
    """Open a return visit that follows a job already in the book."""
    store = context.store(write=True)
    earlier = resolve_workorder(store, reference)
    orders = WorkOrderRepository(store)
    new_code = code or _next_code(orders, earlier.code)
    opened = orders.create(
        code=new_code,
        customer_id=earlier.customer_id,
        site_id=earlier.site_id,
        asset_id=earlier.asset_id,
        contract_id=earlier.contract_id,
        kind=earlier.kind,
        priority=earlier.priority,
        summary=summary or f"Return visit after {earlier.code}",
        follows_up_id=earlier.id,
    )
    if technician_reference and scheduled_for:
        technician = resolve_technician(store, technician_reference)
        opened = WorkOrderLifecycle(store).schedule(
            opened.id, technician_id=technician.id, scheduled_for=parse_moment(scheduled_for)
        )
    emit_record(context, data=asdict(opened), sentence=f"{opened.code} follows {earlier.code}")
    return 0


def _next_code(orders: WorkOrderRepository, code: str) -> str:
    """The first free code after the job being followed up."""
    candidate = f"{code}-2"
    step = 2
    while orders.find_by_code(candidate) is not None:
        step += 1
        candidate = f"{code}-{step}"
    return candidate
