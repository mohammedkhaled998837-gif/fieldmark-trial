"""Work orders: the job itself, and the promises attached to it."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, timedelta

from fieldmark.clock import format_instant, local_day, parse_instant, to_utc
from fieldmark.db.rows import Row
from fieldmark.db.store import Store
from fieldmark.domain.assets import AssetRepository
from fieldmark.domain.contract_coverage import ContractCoverage
from fieldmark.domain.contracts import ContractRepository
from fieldmark.domain.customers import CustomerRepository
from fieldmark.domain.sites import Site, SiteRepository
from fieldmark.domain.validation import (
    check_choice,
    normalise_code,
    optional_text,
    require_text,
)
from fieldmark.domain.workorder_clock import due_at
from fieldmark.errors import ConflictError, NotFoundError, ValidationError
from fieldmark.ids import WORK_ORDER

ENTITY = "work_order"
KINDS = ("corrective", "preventive", "inspection", "installation")
PRIORITIES = ("low", "normal", "high", "critical")
STATUSES = (
    "draft",
    "scheduled",
    "in_progress",
    "on_hold",
    "completed",
    "invoiced",
    "cancelled",
)


@dataclass(frozen=True)
class WorkOrder:
    """One job to be attended, and the promises attached to it."""

    id: str
    code: str
    customer_id: str
    site_id: str
    asset_id: str | None
    contract_id: str | None
    kind: str
    priority: str
    status: str
    summary: str
    description: str | None
    reported_at: str
    scheduled_for: str | None
    assigned_technician_id: str | None
    responded_at: str | None
    completed_at: str | None
    resolution_note: str | None
    response_due_at: str | None
    resolution_due_at: str | None
    follows_up_id: str | None
    created_at: str
    updated_at: str

    @classmethod
    def from_row(cls, row: Row) -> WorkOrder:
        return cls(
            id=row.text("id"),
            code=row.text("code"),
            customer_id=row.text("customer_id"),
            site_id=row.text("site_id"),
            asset_id=row.optional_text("asset_id"),
            contract_id=row.optional_text("contract_id"),
            kind=row.text("kind"),
            priority=row.text("priority"),
            status=row.text("status"),
            summary=row.text("summary"),
            description=row.optional_text("description"),
            reported_at=row.text("reported_at"),
            scheduled_for=row.optional_text("scheduled_for"),
            assigned_technician_id=row.optional_text("assigned_technician_id"),
            responded_at=row.optional_text("responded_at"),
            completed_at=row.optional_text("completed_at"),
            resolution_note=row.optional_text("resolution_note"),
            response_due_at=row.optional_text("response_due_at"),
            resolution_due_at=row.optional_text("resolution_due_at"),
            follows_up_id=row.optional_text("follows_up_id"),
            created_at=row.text("created_at"),
            updated_at=row.text("updated_at"),
        )

    @property
    def reported(self) -> datetime:
        return parse_instant(self.reported_at)


class WorkOrderRepository:
    """Opens work orders and reads them back."""

    def __init__(self, store: Store) -> None:
        self._store = store
        self._customers = CustomerRepository(store)
        self._sites = SiteRepository(store)
        self._assets = AssetRepository(store)
        self._contracts = ContractRepository(store)
        self._coverage = ContractCoverage(store)

    def _refuse_a_future_report(self, reported_at: datetime) -> None:
        """Refuse a job said to have been reported more than a month ahead.

        A dispatcher typing the year wrong turns one job into a work order that
        is not late yet, keeps the backlog's oldest age at zero and answers a
        promise nobody made. A visit booked a few weeks out is a plan and is
        allowed; a reported time further ahead than that is a typo, and the
        month of grace is wide enough for a call logged ahead of a shift.
        """
        ahead = reported_at - self._store.clock.now()
        if ahead > timedelta(days=30):
            raise ValidationError(
                "a job cannot be reported more than a month ahead",
                field="reported_at",
                value=reported_at.isoformat(),
            )

    def create(
        self,
        *,
        code: str,
        customer_id: str,
        site_id: str,
        kind: str,
        priority: str,
        summary: str,
        description: str | None = None,
        asset_id: str | None = None,
        contract_id: str | None = None,
        reported_at: datetime | None = None,
        follows_up_id: str | None = None,
    ) -> WorkOrder:
        """Open a job, and work out when its promises fall due."""
        site = self._checked_site(customer_id, site_id, asset_id, contract_id, follows_up_id)
        clean_code = normalise_code(code)
        chosen_kind = check_choice(kind, field="kind", allowed=KINDS)
        chosen_priority = check_choice(priority, field="priority", allowed=PRIORITIES)
        clean_summary = require_text(summary, field="summary", maximum=200)
        clean_description = optional_text(description, field="description", maximum=4000)
        moment = to_utc(reported_at) if reported_at is not None else self._store.clock.now()
        self._refuse_a_future_report(moment)
        response_due, resolution_due = self._promises(contract_id, chosen_priority, moment, site)
        now = format_instant(self._store.clock.now())
        with self._store.write(ENTITY):
            if self.find_by_code(clean_code) is not None:
                raise ConflictError(
                    f"work order {clean_code} already exists", field="code", value=clean_code
                )
            work_order_id = self._store.ids.new(WORK_ORDER)
            self._store.execute(
                "INSERT INTO work_orders (id, code, customer_id, site_id, asset_id, contract_id,"
                " kind, priority, status, summary, description, reported_at, response_due_at,"
                " resolution_due_at, created_at, updated_at, follows_up_id)"
                " VALUES (?, ?, ?, ?, ?, ?, ?, ?, 'draft', ?, ?, ?, ?, ?, ?, ?, ?)",
                (
                    work_order_id,
                    clean_code,
                    customer_id,
                    site_id,
                    asset_id,
                    contract_id,
                    chosen_kind,
                    chosen_priority,
                    clean_summary,
                    clean_description,
                    format_instant(moment),
                    response_due,
                    resolution_due,
                    now,
                    now,
                    follows_up_id,
                ),
            )
            self._store.audit(
                "work_order.created",
                ENTITY,
                work_order_id,
                {
                    "code": clean_code,
                    "priority": chosen_priority,
                    "contract_id": contract_id,
                    "follows_up_id": follows_up_id,
                },
            )
        return self.get(work_order_id)

    def check_unbilled(self, order: WorkOrder, *, excluding: str | None = None) -> None:
        bills = self._store.query_all(
            """SELECT DISTINCT i.number FROM invoices i
            JOIN invoice_lines l ON l.invoice_id=i.id WHERE l.work_order_id=?
            AND i.status!='void' AND (? IS NULL OR i.id!=?) ORDER BY i.number""",
            (order.id, excluding, excluding),
        )
        if bills:
            actions = " ".join(
                f"Use invoice show {row.text('number')} and, if entered in error, "
                f"invoice void {row.text('number')} --reason TEXT."
                for row in bills
            )
            raise ConflictError(
                f"Job {order.code} is already on an invoice. {actions} "
                f"For extra work use workorder follow-up {order.code}."
            )

    def set_asset(self, job: str, asset: str) -> WorkOrder:
        """Attach the equipment before either billing route locks the job."""
        with self._store.transaction():
            order = self.get(job)
            self.check_unbilled(order)
            if order.status == "cancelled":
                raise ConflictError(f"Cancelled job. Check workorder show {order.code}")
            equipment = self._assets.for_site(order.site_id, asset)
            if order.contract_id:
                day = local_day(order.reported, self._sites.get(order.site_id).timezone)
                if not self._coverage.coverage_on(order.contract_id, asset, day):
                    raise ConflictError(
                        f"Equipment outside cover on {day}. Repeat workorder "
                        f"set-asset {order.code} --asset with a covered code"
                    )
            with self._store.mutate(
                "work_order.asset_changed",
                ENTITY,
                job,
                {"previous": order.asset_id, "asset_id": equipment.id},
            ):
                self._store.execute("UPDATE work_orders SET asset_id=? WHERE id=?", (asset, job))
            return self.get(job)

    def _checked_site(
        self,
        customer_id: str,
        site_id: str,
        asset_id: str | None,
        contract_id: str | None,
        follows_up_id: str | None,
    ) -> Site:
        """The site the job is at, once everything it points at has been checked.

        A job that names a place, a piece of equipment, a contract or an earlier
        job is only as good as those references: a site from another customer or
        a contract that does not cover this equipment would bill the wrong book.
        """
        self._customers.get(customer_id)
        site = self._sites.for_customer(customer_id, site_id)
        if asset_id is not None:
            self._assets.for_site(site_id, asset_id)
        if contract_id is not None:
            self._check_contract(contract_id, customer_id, asset_id)
        if follows_up_id is not None:
            earlier = self.get(follows_up_id)
            if earlier.customer_id != customer_id or earlier.site_id != site_id:
                raise ValidationError(
                    "a follow-up belongs to the same customer and place as the job it follows",
                    field="follows_up_id",
                    value=follows_up_id,
                )
            if earlier.status == "cancelled":
                # A cancelled job was work nobody did, so nothing can have come
                # back from it: the callback page would count a return visit to
                # a fault the trade never attended.
                raise ValidationError(
                    "a follow-up cannot follow a cancelled job",
                    field="follows_up_id",
                    value=follows_up_id,
                    status=earlier.status,
                )
        return site

    def _check_contract(self, contract_id: str, customer_id: str, asset_id: str | None) -> None:
        """A job may only lean on a contract that covers this customer and asset."""
        contract = self._contracts.get(contract_id)
        if contract.customer_id != customer_id:
            raise ValidationError(
                "the contract belongs to a different customer",
                field="contract_id",
                customer_id=customer_id,
            )
        if contract.status not in {"active", "suspended"}:
            raise ValidationError(
                "only a contract in force can carry a promise",
                field="contract_id",
                status=contract.status,
            )
        if asset_id is not None:
            covered = {asset.id for asset in self._coverage.covered_assets(contract_id)}
            if asset_id not in covered:
                raise ValidationError(
                    "the contract does not cover this equipment",
                    field="contract_id",
                    asset_id=asset_id,
                )

    def _promises(
        self, contract_id: str | None, priority: str, moment: datetime, site: Site
    ) -> tuple[str | None, str | None]:
        """When the response and the resolution fall due, in attendance time."""
        if contract_id is None:
            return None, None
        term = self._contracts.term_for(contract_id, priority)
        response = due_at(
            moment,
            term.response_minutes,
            opens=site.service_window_start,
            closes=site.service_window_end,
            timezone=site.timezone,
        )
        resolution = due_at(
            moment,
            term.resolution_minutes,
            opens=site.service_window_start,
            closes=site.service_window_end,
            timezone=site.timezone,
        )
        return format_instant(response), format_instant(resolution)

    def get(self, work_order_id: str) -> WorkOrder:
        row = self._store.query_one("SELECT * FROM work_orders WHERE id = ?", (work_order_id,))
        if row is None:
            raise NotFoundError(
                f"no work order with id {work_order_id}", entity=ENTITY, id=work_order_id
            )
        return WorkOrder.from_row(row)

    def find_by_code(self, code: str) -> WorkOrder | None:
        row = self._store.query_one(
            "SELECT * FROM work_orders WHERE code = ?", (normalise_code(code),)
        )
        return None if row is None else WorkOrder.from_row(row)

    def list_for_site(self, site_id: str) -> list[WorkOrder]:
        rows = self._store.query_all(
            "SELECT * FROM work_orders WHERE site_id = ? ORDER BY reported_at DESC", (site_id,)
        )
        return [WorkOrder.from_row(row) for row in rows]

    def follow_ups(self, work_order_id: str) -> list[WorkOrder]:
        """Every job opened because this one did not hold, oldest first."""
        rows = self._store.query_all(
            "SELECT * FROM work_orders WHERE follows_up_id = ? ORDER BY reported_at",
            (work_order_id,),
        )
        return [WorkOrder.from_row(row) for row in rows]

    def list_all(self) -> list[WorkOrder]:
        """Every job in the book, oldest reported first."""
        rows = self._store.query_all("SELECT * FROM work_orders ORDER BY reported_at")
        return [WorkOrder.from_row(row) for row in rows]

    def list_open(self) -> list[WorkOrder]:
        rows = self._store.query_all(
            "SELECT * FROM work_orders WHERE status NOT IN ('completed', 'invoiced', 'cancelled')"
            " ORDER BY reported_at"
        )
        return [WorkOrder.from_row(row) for row in rows]

    def list_by_contract(self, contract_id: str) -> list[WorkOrder]:
        """Every job opened under one contract, oldest first."""
        rows = self._store.query_all(
            "SELECT * FROM work_orders WHERE contract_id = ? ORDER BY reported_at",
            (contract_id,),
        )
        return [WorkOrder.from_row(row) for row in rows]

    def count_by_status(self) -> dict[str, int]:
        rows = self._store.query_all(
            "SELECT status, count(*) AS total FROM work_orders GROUP BY status ORDER BY status"
        )
        return {row.text("status"): row.integer("total") for row in rows}
