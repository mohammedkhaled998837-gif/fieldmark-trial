"""The tables as they were built, one migration at a time.

This is the history of the schema: the early steps live in ``schema_early`` and
the later ones here, so the current shape stays readable in ``schema.py``.
Nothing here is ever edited after it has shipped; a change is a new migration
appended to the list.
"""

from __future__ import annotations

from fieldmark.db.migration import Migration
from fieldmark.db.schema_early import MIGRATION_1, MIGRATION_2, MIGRATION_3, MIGRATION_4

__all__ = [
    "MIGRATION_1",
    "MIGRATION_2",
    "MIGRATION_3",
    "MIGRATION_4",
    "MIGRATION_5",
    "MIGRATION_6",
    "MIGRATION_7",
]


MIGRATION_5 = Migration(
    version=5,
    name="parts_and_stock",
    statements=(
        """
        CREATE TABLE parts (
            id TEXT PRIMARY KEY,
            sku TEXT NOT NULL UNIQUE CHECK (length(trim(sku)) BETWEEN 1 AND 32),
            name TEXT NOT NULL CHECK (length(trim(name)) BETWEEN 1 AND 120),
            category TEXT NOT NULL CHECK (length(trim(category)) BETWEEN 1 AND 48),
            unit TEXT NOT NULL DEFAULT 'each'
                CHECK (unit IN ('each', 'metre', 'litre', 'kilogram', 'pack')),
            unit_cost_cents INTEGER NOT NULL CHECK (unit_cost_cents >= 0),
            sell_price_cents INTEGER NOT NULL CHECK (sell_price_cents >= 0),
            reorder_point INTEGER NOT NULL DEFAULT 0 CHECK (reorder_point >= 0),
            active INTEGER NOT NULL DEFAULT 1 CHECK (active IN (0, 1)),
            created_at TEXT NOT NULL,
            updated_at TEXT NOT NULL
        )
        """,
        """
        CREATE TABLE stock_locations (
            id TEXT PRIMARY KEY,
            code TEXT NOT NULL UNIQUE CHECK (length(trim(code)) BETWEEN 1 AND 24),
            name TEXT NOT NULL CHECK (length(trim(name)) BETWEEN 1 AND 80),
            kind TEXT NOT NULL CHECK (kind IN ('warehouse', 'van')),
            technician_id TEXT REFERENCES technicians (id) ON DELETE RESTRICT,
            created_at TEXT NOT NULL,
            CHECK (kind = 'van' OR technician_id IS NULL)
        )
        """,
        """
        CREATE TABLE stock_moves (
            id TEXT PRIMARY KEY,
            part_id TEXT NOT NULL REFERENCES parts (id) ON DELETE RESTRICT,
            location_id TEXT NOT NULL REFERENCES stock_locations (id) ON DELETE RESTRICT,
            kind TEXT NOT NULL
                CHECK (kind IN ('receipt', 'issue', 'return', 'transfer_in', 'transfer_out',
                                'adjustment')),
            quantity INTEGER NOT NULL CHECK (quantity <> 0),
            work_order_id TEXT REFERENCES work_orders (id) ON DELETE RESTRICT,
            note TEXT,
            recorded_at TEXT NOT NULL,
            created_at TEXT NOT NULL
        )
        """,
        "CREATE INDEX stock_moves_part_location ON stock_moves (part_id, location_id)",
        """
        CREATE TABLE part_reservations (
            id TEXT PRIMARY KEY,
            work_order_id TEXT NOT NULL REFERENCES work_orders (id) ON DELETE CASCADE,
            part_id TEXT NOT NULL REFERENCES parts (id) ON DELETE RESTRICT,
            location_id TEXT NOT NULL REFERENCES stock_locations (id) ON DELETE RESTRICT,
            quantity INTEGER NOT NULL CHECK (quantity > 0),
            status TEXT NOT NULL DEFAULT 'held'
                CHECK (status IN ('held', 'issued', 'released')),
            created_at TEXT NOT NULL,
            resolved_at TEXT
        )
        """,
        "CREATE INDEX part_reservations_work_order ON part_reservations (work_order_id)",
        "CREATE INDEX part_reservations_open ON part_reservations (part_id, location_id)"
        " WHERE status = 'held'",
    ),
)

MIGRATION_6 = Migration(
    version=6,
    name="invoices_and_payments",
    statements=(
        """
        CREATE TABLE invoices (
            id TEXT PRIMARY KEY,
            number TEXT NOT NULL UNIQUE CHECK (length(trim(number)) BETWEEN 1 AND 32),
            customer_id TEXT NOT NULL REFERENCES customers (id) ON DELETE RESTRICT,
            issued_on TEXT,
            due_on TEXT,
            status TEXT NOT NULL DEFAULT 'draft'
                CHECK (status IN ('draft', 'issued', 'part_paid', 'paid', 'void')),
            subtotal_cents INTEGER NOT NULL DEFAULT 0 CHECK (subtotal_cents >= 0),
            tax_cents INTEGER NOT NULL DEFAULT 0 CHECK (tax_cents >= 0),
            total_cents INTEGER NOT NULL DEFAULT 0 CHECK (total_cents >= 0),
            notes TEXT,
            created_at TEXT NOT NULL,
            updated_at TEXT NOT NULL
        )
        """,
        "CREATE INDEX invoices_customer ON invoices (customer_id, status)",
        """
        CREATE TABLE invoice_lines (
            id TEXT PRIMARY KEY,
            invoice_id TEXT NOT NULL REFERENCES invoices (id) ON DELETE CASCADE,
            kind TEXT NOT NULL
                CHECK (kind IN ('labour', 'parts', 'contract_fee', 'adjustment')),
            description TEXT NOT NULL CHECK (length(trim(description)) BETWEEN 1 AND 200),
            quantity INTEGER NOT NULL CHECK (quantity > 0),
            unit_price_cents INTEGER NOT NULL CHECK (unit_price_cents >= 0),
            amount_cents INTEGER NOT NULL CHECK (amount_cents >= 0),
            tax_rate_bp INTEGER NOT NULL CHECK (tax_rate_bp BETWEEN 0 AND 10000),
            work_order_id TEXT REFERENCES work_orders (id) ON DELETE RESTRICT,
            contract_id TEXT REFERENCES service_contracts (id) ON DELETE RESTRICT,
            position INTEGER NOT NULL
        )
        """,
        "CREATE INDEX invoice_lines_invoice ON invoice_lines (invoice_id, position)",
        """
        CREATE TABLE payments (
            id TEXT PRIMARY KEY,
            invoice_id TEXT NOT NULL REFERENCES invoices (id) ON DELETE RESTRICT,
            amount_cents INTEGER NOT NULL CHECK (amount_cents > 0),
            received_on TEXT NOT NULL,
            method TEXT NOT NULL CHECK (method IN ('bank_transfer', 'card', 'cash', 'cheque')),
            reference TEXT,
            created_at TEXT NOT NULL
        )
        """,
        "CREATE INDEX payments_invoice ON payments (invoice_id)",
    ),
)

MIGRATION_7 = Migration(
    version=7,
    name="preventive_maintenance_cadence",
    statements=(
        "ALTER TABLE service_contracts ADD COLUMN pm_interval_days INTEGER NOT NULL DEFAULT 0"
        " CHECK (pm_interval_days BETWEEN 0 AND 730)",
    ),
)
