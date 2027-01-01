"""Shared fixtures: a fixed clock, a fresh database, and a CLI runner.

Imports of the package happen inside the fixtures so that a checkout missing a
later layer can still collect the tests that belong to an earlier one.
"""

from __future__ import annotations

from collections.abc import Callable, Iterator
from datetime import datetime, timezone
from pathlib import Path
from typing import TYPE_CHECKING

import pytest

from tests.desk_day import desk_day

__all__ = ["desk_day"]

if TYPE_CHECKING:
    from fieldmark.clock import FrozenClock
    from fieldmark.db.store import Store

ACTOR = "dispatcher@example.com"
START = datetime(2026, 3, 2, 8, 0, tzinfo=timezone.utc)


@pytest.fixture
def clock() -> FrozenClock:
    from fieldmark.clock import FrozenClock

    return FrozenClock(START)


@pytest.fixture
def db_path(tmp_path: Path) -> Path:
    return tmp_path / "fieldmark.db"


@pytest.fixture
def store(db_path: Path, clock: FrozenClock) -> Iterator[Store]:
    from fieldmark.db.store import Store

    opened = Store.open(db_path, clock, actor=ACTOR, create=True)
    yield opened
    opened.close()


@pytest.fixture
def env(db_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    """Point the CLI at a temporary database with a named operator."""
    monkeypatch.setenv("FIELDMARK_DB", str(db_path))
    monkeypatch.setenv("FIELDMARK_ACTOR", ACTOR)
    monkeypatch.setenv("FIELDMARK_LOG_LEVEL", "error")
    monkeypatch.setenv("FIELDMARK_LOG_JSON", "0")
    monkeypatch.delenv("FIELDMARK_SENTRY_DSN", raising=False)
    return db_path


@pytest.fixture
def run(env: Path, capsys: pytest.CaptureFixture[str]) -> Callable[..., tuple[int, str, str]]:
    """Invoke the real entry point and return status, stdout and stderr."""
    from fieldmark.cli.main import main

    def invoke(*args: str) -> tuple[int, str, str]:
        status = main(list(args))
        captured = capsys.readouterr()
        return status, captured.out, captured.err

    return invoke


@pytest.fixture
def cli_runner_output(env: Path) -> str:
    """The text of ``fieldmark --help``, rendered without a subprocess."""
    from click.testing import CliRunner

    from fieldmark.cli.main import cli

    result = CliRunner().invoke(cli, ["--help"])
    assert result.exit_code == 0, result.output
    return result.output


@pytest.fixture
def prepared(run: Callable[..., tuple[int, str, str]]) -> Callable[..., tuple[int, str, str]]:
    """A database holding one account, one site and one piece of equipment."""
    run("init")
    run("customer", "add", "--code", "ACME", "--name", "Acme Ltd", "--email", "ap@acme.example")
    run(
        "site",
        "add",
        "--customer",
        "ACME",
        "--code",
        "HQ",
        "--name",
        "Head office",
        "--timezone",
        "Europe/Berlin",
        "--city",
        "Berlin",
    )
    run(
        "asset",
        "add",
        "--customer",
        "ACME",
        "--site",
        "HQ",
        "--code",
        "CH-01",
        "--name",
        "Rooftop chiller",
        "--category",
        "chiller",
    )
    return run


@pytest.fixture
def account(store: Store) -> object:
    """One account, for tests that need a customer to hang records on."""
    from fieldmark.domain.customers import CustomerRepository

    return CustomerRepository(store).create(code="ACME", name="Acme Ltd")


@pytest.fixture
def site(store: Store, account: object) -> object:
    """One site under that account, open around the clock."""
    from fieldmark.domain.sites import SiteRepository

    return SiteRepository(store).create(
        customer_id=account.id,  # type: ignore[attr-defined]
        code="HQ",
        name="Head office",
        timezone="UTC",
    )


@pytest.fixture
def asset(store: Store, site: object) -> object:
    """One chiller standing at that site."""
    from fieldmark.domain.assets import AssetRepository

    return AssetRepository(store).create(
        site_id=site.id,  # type: ignore[attr-defined]
        code="CH-01",
        name="Chiller",
        category="chiller",
    )


@pytest.fixture
def contract(store: Store, account: object, asset: object) -> object:
    """One active contract covering that chiller, with tax and a parts markup."""
    from fieldmark.domain.contract_coverage import ContractCoverage
    from fieldmark.domain.contract_lifecycle import ContractLifecycle
    from fieldmark.domain.contracts import ContractRepository

    drafted = ContractRepository(store).create(
        customer_id=account.id,  # type: ignore[attr-defined]
        code="PM-1",
        name="Cover",
        coverage="parts_and_labour",
        billing_cadence="monthly",
        price_cents=45_000,
        labour_rate_cents=8_500,
        tax_rate_bp=1_900,
        parts_markup_bp=1_000,
        starts_on="2026-03-01",
        ends_on="2027-02-28",
    )
    ContractCoverage(store).cover_asset(drafted.id, asset.id)  # type: ignore[attr-defined]
    return ContractLifecycle(store).activate(drafted.id)


#: The commands that put one of everything in the book, in the order they have
#: to run: a site needs a customer, an asset needs a site, a job needs both.
SEED_STEPS: tuple[tuple[str, ...], ...] = (
    ("init",),
    ("customer", "add", "--code", "ACME", "--name", "Acme Ltd", "--email", "ap@acme.example"),
    (
        "site",
        "add",
        "--customer",
        "ACME",
        "--code",
        "HQ",
        "--name",
        "Head office",
        "--timezone",
        "Europe/Berlin",
        "--city",
        "Berlin",
    ),
    (
        "asset",
        "add",
        "--customer",
        "ACME",
        "--site",
        "HQ",
        "--code",
        "CH-1",
        "--name",
        "Chiller",
        "--category",
        "chiller",
    ),
    (
        "contract",
        "add",
        "--customer",
        "ACME",
        "--code",
        "PM-1",
        "--name",
        "Cover",
        "--coverage",
        "parts_and_labour",
        "--cadence",
        "monthly",
        "--price",
        "450.00",
        "--labour-rate",
        "85.00",
        "--starts",
        "2026-03-01",
        "--ends",
        "2027-02-28",
    ),
    ("technician", "add", "--code", "T-01", "--name", "Sam Rivera"),
    (
        "stock",
        "add-location",
        "--code",
        "WH-1",
        "--name",
        "Main store",
        "--kind",
        "warehouse",
    ),
    (
        "stock",
        "add-part",
        "--sku",
        "FILT-1",
        "--name",
        "Filter",
        "--category",
        "consumable",
        "--cost",
        "20.00",
        "--price",
        "35.00",
    ),
    (
        "purchase",
        "add-supplier",
        "--code",
        "SUP-1",
        "--name",
        "Parts Ltd",
        "--email",
        "sales@parts.example",
    ),
    (
        "workorder",
        "open",
        "--customer",
        "ACME",
        "--site",
        "HQ",
        "--code",
        "WO-1",
        "--kind",
        "corrective",
        "--priority",
        "normal",
        "--summary",
        "Chiller tripped",
    ),
)


@pytest.fixture
def seeded_book(run: Callable[..., tuple[int, str, str]]) -> Callable[..., None]:
    """One book with every reference the commands take, built through the CLI.

    A test that needs a customer, a site, an asset, a contract, a technician, a
    shelf, a part, a supplier and a job asks for this rather than writing the
    nine commands again: the commands are the fixture, so a change to one of
    them shows up here instead of in six tests.
    """

    def seed() -> None:
        for args in SEED_STEPS:
            status, _, err = run(*args)
            assert status == 0, err

    return seed
