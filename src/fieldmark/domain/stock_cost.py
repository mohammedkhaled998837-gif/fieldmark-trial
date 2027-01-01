"""Moving average at a single location, with the last unit taking the balance."""

from fieldmark.db.store import Store


def share(value: int, units: int, quantity: int) -> int:
    """Round one extended amount, never the unit price before multiplying."""
    return (value * quantity + units // 2) // units


def shelf_cost(store: Store, part: str, location: str, quantity: int, fallback: int) -> int:
    row = store.query_one(
        """SELECT sum(quantity) AS units,sum(value_cents) AS balance
        FROM stock_ledger WHERE part_id=? AND location_id=? HAVING sum(quantity)>0""",
        (part, location),
    )
    if row is None:
        return fallback * quantity
    return share(row.integer("balance"), row.integer("units"), quantity)


def fit(store: Store, entry: str, units: int, value: int) -> None:
    store.execute(
        "INSERT INTO fitting_costs(reservation_id,units,cost) VALUES(?,?,?)", (entry, units, value)
    )


def take_back(store: Store, entry: str, units: int) -> int:
    """Undo the latest fitting first, at its issue value even after later receipts."""
    from fieldmark.errors import ConflictError

    value = 0
    for layer in store.query_all(
        """SELECT id,units,cost FROM fitting_costs
          WHERE reservation_id=? AND units>0 ORDER BY id DESC""",
        (entry,),
    ):
        count = layer.integer("units")
        returned = min(count, units)
        cost = share(layer.integer("cost"), count, returned)
        store.execute(
            "UPDATE fitting_costs SET units=units-?,cost=cost-? WHERE id=?",
            (returned, cost, layer.integer("id")),
        )
        value += cost
        units -= returned
        if units == 0:
            return value
    raise ConflictError("Missing issue cost. Check workorder entries before returning parts")
