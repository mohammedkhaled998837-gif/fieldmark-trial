"""Accepting a record by identifier or by the code an operator knows."""

from __future__ import annotations

from collections.abc import Callable
from typing import TypeVar, cast

import click

from fieldmark.db.store import Store
from fieldmark.domain.assets import Asset, AssetRepository
from fieldmark.domain.billing import BillingService
from fieldmark.domain.billing_reads import Invoice
from fieldmark.domain.contracts import Contract, ContractRepository
from fieldmark.domain.customers import Customer, CustomerRepository
from fieldmark.domain.inventory import InventoryRepository, Part, StockLocation
from fieldmark.domain.sites import Site, SiteRepository
from fieldmark.domain.technicians import Technician, TechnicianRepository
from fieldmark.domain.workorders import WorkOrder, WorkOrderRepository
from fieldmark.errors import NotFoundError
from fieldmark.ids import (
    ASSET,
    CONTRACT,
    CUSTOMER,
    INVOICE,
    PART,
    SITE,
    TECHNICIAN,
    WORK_ORDER,
)

Record = TypeVar("Record")


def _lookup(
    reference: str,
    *,
    prefix: str,
    entity: str,
    by_id: Callable[[str], Record],
    by_code: Callable[[str], Record | None],
) -> Record:
    """Take an identifier at face value, otherwise search the readable code."""
    if reference.startswith(f"{prefix}_"):
        return by_id(reference)
    found = by_code(reference)
    if found is None:
        raise NotFoundError(f"no {entity} with code {reference}", entity=entity, value=reference)
    return found


def _resolve(
    reference: str,
    *,
    prefix: str,
    entity: str,
    repository: object,
    by_id: str = "get",
    by_code: str = "find_by_code",
) -> object:
    """Find a record by its identifier or by the code an operator knows."""
    find_id = getattr(repository, by_id)
    if reference.startswith(f"{prefix}_"):
        return find_id(reference)
    found = getattr(repository, by_code)(reference)
    if found is None:
        raise NotFoundError(f"no {entity} with code {reference}", entity=entity, value=reference)
    return found


def customer(store: Store, reference: str) -> Customer:
    """Look a customer up by id or by its unique code."""
    return cast(
        Customer,
        _resolve(
            reference, prefix=CUSTOMER, entity="customer", repository=CustomerRepository(store)
        ),
    )


def _resolve_in(
    reference: str,
    *,
    prefix: str,
    entity: str,
    repository: object,
    parent_id: str,
) -> object:
    """Find a record whose code is unique only inside a parent record."""
    find_id = repository.get  # type: ignore[attr-defined]
    if reference.startswith(f"{prefix}_"):
        return find_id(reference)
    found = repository.find_by_code(parent_id, reference)  # type: ignore[attr-defined]
    if found is None:
        raise NotFoundError(f"no {entity} with code {reference}", entity=entity, value=reference)
    return found


def site(store: Store, customer_id: str, reference: str) -> Site:
    """Look a site up by id, or by its code within one customer."""
    found = _resolve_in(
        reference,
        prefix=SITE,
        entity="site",
        repository=SiteRepository(store),
        parent_id=customer_id,
    )
    return cast(Site, found)


def asset(store: Store, site_id: str, reference: str) -> Asset:
    """Look an asset up by id, or by its tag within one site."""
    found = _resolve_in(
        reference,
        prefix=ASSET,
        entity="asset",
        repository=AssetRepository(store),
        parent_id=site_id,
    )
    return cast(Asset, found)


def locate(store: Store, customer_reference: str, site_reference: str) -> tuple[Customer, Site]:
    """Resolve the account and the location a command works inside."""
    account = customer(store, customer_reference)
    return account, site(store, account.id, site_reference)


def contract(store: Store, customer_id: str, reference: str) -> Contract:
    """Look a contract up by id, or by its code within one customer."""
    found = _resolve_in(
        reference,
        prefix=CONTRACT,
        entity="contract",
        repository=ContractRepository(store),
        parent_id=customer_id,
    )
    return cast(Contract, found)


def technician(store: Store, reference: str) -> Technician:
    """Look a technician up by id or by the code on the rota."""
    return cast(
        Technician,
        _resolve(
            reference,
            prefix=TECHNICIAN,
            entity="technician",
            repository=TechnicianRepository(store),
        ),
    )


def workorder(store: Store, reference: str) -> WorkOrder:
    """Look a work order up by id or by its code."""
    return cast(
        WorkOrder,
        _resolve(
            reference, prefix=WORK_ORDER, entity="work_order", repository=WorkOrderRepository(store)
        ),
    )


def invoice(store: Store, reference: str) -> Invoice:
    """Look an invoice up by id or by its number."""
    return cast(
        Invoice,
        _resolve(
            reference,
            prefix=INVOICE,
            entity="invoice",
            repository=BillingService(store),
            by_code="find_by_number",
        ),
    )


def part(store: Store, reference: str) -> Part:
    """Look a part up by id or by its SKU."""
    return cast(
        Part,
        _resolve(
            reference,
            prefix=PART,
            entity="part",
            repository=InventoryRepository(store),
            by_code="find_by_sku",
        ),
    )


def stock_location(store: Store, reference: str) -> StockLocation:
    """Look a stock location up by id or by its code."""
    return cast(
        StockLocation,
        _resolve(
            reference,
            prefix=PART,
            entity="stock_location",
            repository=InventoryRepository(store),
            by_id="location",
            by_code="find_location_by_code",
        ),
    )


def required(found: object | None, *, kind: str, reference: str) -> object:
    """Take a lookup that may have found nothing and refuse the empty answer."""
    if found is None:
        raise click.UsageError(f"no {kind} with number {reference}")
    return found
