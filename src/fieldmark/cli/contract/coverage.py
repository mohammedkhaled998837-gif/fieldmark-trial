"""Which equipment a contract covers."""

from __future__ import annotations

import click

from fieldmark.cli.context import CliContext
from fieldmark.cli.contract import group
from fieldmark.cli.options import customer_option
from fieldmark.cli.output import emit_record
from fieldmark.cli.resolve import asset as resolve_asset
from fieldmark.cli.resolve import contract as resolve_contract
from fieldmark.cli.resolve import customer as resolve_customer
from fieldmark.cli.resolve import site as resolve_site
from fieldmark.domain.contract_coverage import ContractCoverage


@group.command("cover")
@customer_option()
@click.argument("reference")
@click.option("--site", "site_reference", required=True, help="Site id or code.")
@click.option("--asset", "asset_reference", required=True, help="Asset id or tag.")
@click.option("--from", "covered_from", default=None, help="First day covered, YYYY-MM-DD.")
@click.pass_obj
def cover(
    context: CliContext,
    customer_reference: str,
    reference: str,
    site_reference: str,
    asset_reference: str,
    covered_from: str | None,
) -> int:
    """Put equipment under the contract."""
    store = context.store(write=True)
    account = resolve_customer(store, customer_reference)
    found = resolve_contract(store, account.id, reference)
    location = resolve_site(store, account.id, site_reference)
    equipment = resolve_asset(store, location.id, asset_reference)
    ContractCoverage(store).cover_asset(found.id, equipment.id, covered_from=covered_from)
    emit_record(
        context,
        data={"contract": found.code, "asset": equipment.code},
        sentence=f"{equipment.code} is now covered by {found.code}",
    )
    return 0
