"""Billing a contract period, and the day a piece of money has to sit on.

A fee is earned by days, a range charges the days inside it, and money cannot
arrive before the bill it pays. Each of those was a defect once.
"""

from __future__ import annotations

import pytest

from tests.desk_day import advance_to
from tests.support import _contract_fee


def test_a_month_billed_in_weekly_ranges_adds_up_to_its_fee(store, account, site, contract) -> None:
    """A customer billed every week pays the month's fee, not a week of it.

    A range that cuts a period charges the days inside it. The days outside the
    range were never billed, so the next range has to be able to charge them.
    """
    from fieldmark.domain.billing import BillingService

    billing = BillingService(store)
    weeks = [
        ("2026-03-01", "2026-03-07"),
        ("2026-03-08", "2026-03-14"),
        ("2026-03-15", "2026-03-21"),
        ("2026-03-22", "2026-03-28"),
        ("2026-03-29", "2026-03-31"),
    ]
    total = 0
    for index, (first, last) in enumerate(weeks):
        invoice = billing.invoice_contract_period(
            contract.id, number=f"INV-W{index}", first=first, last=last
        )
        total += _contract_fee(billing, invoice)
    assert total == 45_000


def test_the_rest_of_a_month_can_be_billed_after_its_first_days(
    store, account, site, contract
) -> None:
    """Ten days on one invoice leaves the other twenty-one billable."""
    from fieldmark.domain.billing import BillingService

    billing = BillingService(store)
    first = billing.invoice_contract_period(
        contract.id, number="INV-P1", first="2026-03-01", last="2026-03-10"
    )
    rest = billing.invoice_contract_period(
        contract.id, number="INV-P2", first="2026-03-11", last="2026-03-31"
    )
    assert _contract_fee(billing, first) + _contract_fee(billing, rest) == 45_000


def test_the_same_days_cannot_be_billed_twice_by_a_wider_range(
    store, account, site, contract
) -> None:
    """The days already charged are the ones a second range may not touch."""
    from fieldmark.domain.billing import BillingService
    from fieldmark.errors import ConflictError

    billing = BillingService(store)
    billing.invoice_contract_period(
        contract.id, number="INV-D1", first="2026-03-01", last="2026-03-10"
    )
    with pytest.raises(ConflictError):
        billing.invoice_contract_period(
            contract.id, number="INV-D2", first="2026-03-05", last="2026-03-20"
        )


def test_money_cannot_arrive_before_the_invoice_went_out(store, account, site, contract) -> None:
    """A statement for a day cannot show money against a bill that did not exist.

    The invoice went out on the 10th. A payment dated the 1st was accepted and
    then disappeared: the statement for the 5th skips an invoice that was not
    issued yet, so the customer had paid and the books said nothing.
    """
    from fieldmark.domain.billing import BillingService
    from fieldmark.errors import ValidationError

    billing = BillingService(store)
    invoice = billing.invoice_contract_period(
        contract.id, number="INV-E1", first="2026-03-01", last="2026-03-31"
    )
    advance_to(store, "2026-03-10")
    billing.issue(invoice.id, issued_on="2026-03-10")
    with pytest.raises(ValidationError) as raised:
        billing.record_payment(
            invoice.id, amount_cents=10_000, received_on="2026-03-01", method="cash"
        )
    assert raised.value.context["field"] == "received_on"


def test_a_credit_cannot_be_dated_before_the_invoice_went_out(
    store, account, site, contract
) -> None:
    """A credit note is dated in the book after the bill it takes money off."""
    from fieldmark.domain.billing import BillingService
    from fieldmark.errors import ValidationError

    billing = BillingService(store)
    invoice = billing.invoice_contract_period(
        contract.id, number="INV-E2", first="2026-03-01", last="2026-03-31"
    )
    advance_to(store, "2026-03-10")
    billing.issue(invoice.id, issued_on="2026-03-10")
    with pytest.raises(ValidationError) as raised:
        billing.credit(
            invoice.id,
            number="CRN-E2",
            amount_cents=5_000,
            reason="goodwill",
            issued_on="2026-03-02",
        )
    assert raised.value.context["field"] == "issued_on"


def test_a_price_rise_does_not_restate_stock_bought_before_it(store) -> None:
    """Stock is worth what it cost on the day it came in.

    The valuation read the part's price as it stood when the report ran, so a
    supplier raising his price today raised the value of everything already on
    the shelf, and cut the margin on every job that had already used a part.
    """
    from fieldmark.domain.inventory import InventoryRepository
    from fieldmark.domain.reporting.stock import stock_valuation

    inventory = InventoryRepository(store)
    part = inventory.add_part(
        sku="FLT-901",
        name="Filter",
        category="consumable",
        unit_cost_cents=1_000,
        sell_price_cents=2_000,
    )
    shelf = inventory.add_location(code="WH-91", name="Main", kind="warehouse")
    inventory.record_move(part_id=part.id, location_id=shelf.id, kind="receipt", quantity=3)
    assert inventory.valuation_cents() == 3_000

    # The catalogue's price today, the way a buyer changes it on the part row.
    store.execute(
        "UPDATE parts SET unit_cost_cents = 2000, sell_price_cents = 3000 WHERE id = ?",
        (part.id,),
    )

    assert inventory.valuation_cents() == 3_000
    assert stock_valuation(store).cost_cents == 3_000


def test_an_annual_fee_is_earned_over_the_year_it_covers(store, account, site, contract) -> None:
    """A year of cover billed in March is twelve months of earning, not one.

    Recognising the fee on the day the bill went out made March look like a year
    and the eleven months after it look empty.
    """
    from fieldmark.domain.billing import BillingService
    from fieldmark.domain.reporting import earned_by_month

    billing = BillingService(store)
    invoice = billing.invoice_contract_period(
        contract.id, number="INV-Y1", first="2026-03-01", last="2027-02-28"
    )
    billing.issue(invoice.id, issued_on="2026-03-01")
    fee = sum(line.amount_cents for line in billing.lines(invoice.id))

    months = {row.month: row for row in earned_by_month(store, months=24)}
    assert months["2026-03"].invoiced_cents == fee
    assert months["2026-03"].earned_cents == 45_000
    assert months["2026-04"].earned_cents == 45_000
    assert months["2027-02"].earned_cents == 45_000
    assert months["2026-03"].deferred_cents == fee - 45_000


def test_the_earned_months_add_back_up_to_the_fee(store, account, site, contract) -> None:
    """Spreading a fee over days divides the cents exactly, never one a month."""
    from fieldmark.domain.billing import BillingService
    from fieldmark.domain.reporting import earned_by_month

    billing = BillingService(store)
    invoice = billing.invoice_contract_period(
        contract.id, number="INV-Y2", first="2026-03-01", last="2027-02-28"
    )
    billing.issue(invoice.id, issued_on="2026-03-01")
    fee = sum(line.amount_cents for line in billing.lines(invoice.id))
    months = earned_by_month(store, months=24)
    assert sum(row.earned_cents for row in months) == fee
    assert sum(row.invoiced_cents for row in months) == fee


def test_earned_can_be_read_for_one_contract(store, account, site, contract) -> None:
    """A manager asking about one agreement should not have to read the book."""
    from fieldmark.domain.billing import BillingService
    from fieldmark.domain.reporting import earned_by_month

    billing = BillingService(store)
    invoice = billing.invoice_contract_period(
        contract.id, number="INV-EC1", first="2026-03-01", last="2026-04-30"
    )
    billing.issue(invoice.id, issued_on="2026-03-01")

    for_one = earned_by_month(store, months=24, contract_id=contract.id)
    assert sum(row.earned_cents for row in for_one) == 90_000
    assert earned_by_month(store, months=24, contract_id="con_nothing") == []


def test_a_credit_takes_the_earning_down_in_the_month_it_was_issued(
    store, account, site, contract
) -> None:
    """A credit note cancels revenue that was booked, so the earning follows it.

    The note is issued in the same month as the invoice here, so the month's
    earning is its fee less the note, and the bill comes down with it.
    """
    from fieldmark.domain.billing import BillingService
    from fieldmark.domain.reporting import earned_by_month

    billing = BillingService(store)
    invoice = billing.invoice_contract_period(
        contract.id, number="INV-EC2", first="2026-03-01", last="2026-03-31"
    )
    billing.issue(invoice.id, issued_on="2026-03-01")
    advance_to(store, "2026-03-05")
    billing.credit(
        invoice.id, number="CN-EC2", amount_cents=5_000, reason="goodwill", issued_on="2026-03-05"
    )

    march = earned_by_month(store, months=24, contract_id=contract.id)[0]
    assert march.earned_cents == 45_000
    assert march.credited_cents == 5_000
    # Gross credit 50.00 includes 50 x 19 / 119 = 7.98 tax.
    assert march.credited_tax_cents == 798
    assert march.net_earned_cents == 40_798


def test_a_credit_on_an_old_invoice_lands_in_the_month_it_was_issued(
    store, account, site, contract
) -> None:
    """The correction reaches the books when it is made, not when the bill was.

    March's cover was billed and earned in March; the credit for it was issued
    in June. June's earning carries the correction, because that is the month
    the books learned about it, and the report shows it as a column of its own
    rather than folding it silently into the fee.
    """
    from fieldmark.domain.billing import BillingService
    from fieldmark.domain.reporting import earned_by_month

    billing = BillingService(store)
    march = billing.invoice_contract_period(
        contract.id, number="INV-EC3", first="2026-03-01", last="2026-03-31"
    )
    billing.issue(march.id, issued_on="2026-03-01")
    advance_to(store, "2026-06-02")
    billing.credit(
        march.id,
        number="CN-EC3",
        amount_cents=3_000,
        reason="late visits",
        issued_on="2026-06-02",
    )

    months = {row.month: row for row in earned_by_month(store, months=24, contract_id=contract.id)}
    assert months["2026-03"].earned_cents == 45_000
    assert months["2026-03"].credited_cents == 0
    assert months["2026-06"].earned_cents == 0
    assert months["2026-06"].credited_cents == 3_000
    # Only 25.21 of a 30.00 credit reverses earnings. The other 4.79 is tax.
    assert months["2026-06"].credited_tax_cents == 479
    assert months["2026-06"].net_earned_cents == -2_521
