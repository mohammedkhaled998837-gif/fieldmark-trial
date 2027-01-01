"""Accepting a record by identifier or by the code an operator knows."""

from __future__ import annotations

from collections.abc import Callable
from functools import partial
from typing import TypeVar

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


def customer(store: Store, reference: str) -> Customer:
    """Look a customer up by id or by its unique code."""
    accounts = CustomerRepository(store)
    return _lookup(
        reference,
        prefix=CUSTOMER,
        entity="customer",
        by_id=accounts.get,
        by_code=accounts.find_by_code,
    )


def site(store: Store, customer_id: str, reference: str) -> Site:
    """Look a site up by id, or by its code within one customer."""
    sites = SiteRepository(store)
    return _lookup(
        reference,
        prefix=SITE,
        entity="site",
        by_id=sites.get,
        by_code=partial(sites.find_by_code, customer_id),
    )


def asset(store: Store, site_id: str, reference: str) -> Asset:
    """Look an asset up by id, or by its tag within one site."""
    assets = AssetRepository(store)
    return _lookup(
        reference,
        prefix=ASSET,
        entity="asset",
        by_id=assets.get,
        by_code=partial(assets.find_by_code, site_id),
    )


def locate(store: Store, customer_reference: str, site_reference: str) -> tuple[Customer, Site]:
    """Resolve the account and the location a command works inside."""
    account = customer(store, customer_reference)
    return account, site(store, account.id, site_reference)


def contract(store: Store, customer_id: str, reference: str) -> Contract:
    """Look a contract up by id, or by its code within one customer."""
    contracts = ContractRepository(store)
    return _lookup(
        reference,
        prefix=CONTRACT,
        entity="contract",
        by_id=contracts.get,
        by_code=partial(contracts.find_by_code, customer_id),
    )


def technician(store: Store, reference: str) -> Technician:
    """Look a technician up by id or by the code on the rota."""
    team = TechnicianRepository(store)
    return _lookup(
        reference,
        prefix=TECHNICIAN,
        entity="technician",
        by_id=team.get,
        by_code=team.find_by_code,
    )


def workorder(store: Store, reference: str) -> WorkOrder:
    """Look a work order up by id or by its code."""
    jobs = WorkOrderRepository(store)
    return _lookup(
        reference,
        prefix=WORK_ORDER,
        entity="work_order",
        by_id=jobs.get,
        by_code=jobs.find_by_code,
    )


def invoice(store: Store, reference: str) -> Invoice:
    """Look an invoice up by id or by its number."""
    billing = BillingService(store)
    return _lookup(
        reference,
        prefix=INVOICE,
        entity="invoice",
        by_id=billing.get,
        by_code=billing.find_by_number,
    )


def part(store: Store, reference: str) -> Part:
    """Look a part up by id or by its SKU."""
    stock = InventoryRepository(store)
    return _lookup(
        reference, prefix=PART, entity="part", by_id=stock.get, by_code=stock.find_by_sku
    )


def stock_location(store: Store, reference: str) -> StockLocation:
    """Look a stock location up by id or by its code."""
    stock = InventoryRepository(store)
    return _lookup(
        reference,
        prefix=PART,
        entity="stock_location",
        by_id=stock.location,
        by_code=stock.find_location_by_code,
    )


def required(found: object | None, *, kind: str, reference: str) -> object:
    """Take a lookup that may have found nothing and refuse the empty answer."""
    if found is None:
        raise click.UsageError(f"no {kind} with number {reference}")
    return found
