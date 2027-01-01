"""The schema, written as append-only migrations.

Each migration is a numbered list of statements. A released migration is never
edited: the only way to change the shape of a stored record is to append a new
one, which keeps every existing database upgradeable in a single pass.
"""

from __future__ import annotations

from fieldmark.db.migration import Migration
from fieldmark.db.schema_history import (
    MIGRATION_1,
    MIGRATION_2,
    MIGRATION_3,
    MIGRATION_4,
    MIGRATION_5,
    MIGRATION_6,
    MIGRATION_7,
)
from fieldmark.db.schema_money import MIGRATION_24, MIGRATION_25, MIGRATION_26

MIGRATION_8 = Migration(
    version=8,
    name="maintenance_visits",
    statements=(
        "CREATE TABLE maintenance_visits ("
        " id TEXT PRIMARY KEY,"
        " contract_id TEXT NOT NULL REFERENCES service_contracts (id),"
        " asset_id TEXT NOT NULL REFERENCES assets (id),"
        " work_order_id TEXT NOT NULL REFERENCES work_orders (id),"
        " due_on TEXT NOT NULL,"
        " created_at TEXT NOT NULL,"
        " UNIQUE (contract_id, asset_id, due_on))",
        "CREATE INDEX maintenance_visits_due ON maintenance_visits (contract_id, due_on)",
    ),
)

MIGRATION_9 = Migration(
    version=9,
    name="technician_cost_rate",
    statements=(
        "ALTER TABLE technicians ADD COLUMN cost_rate_cents INTEGER NOT NULL DEFAULT 0"
        " CHECK (cost_rate_cents >= 0)",
    ),
)

MIGRATION_10 = Migration(
    version=10,
    name="rota_assignments",
    statements=(
        "CREATE TABLE rota_assignments ("
        " id TEXT PRIMARY KEY,"
        " technician_id TEXT NOT NULL REFERENCES technicians (id),"
        " work_order_id TEXT NOT NULL REFERENCES work_orders (id) ON DELETE CASCADE,"
        " starts_at TEXT NOT NULL,"
        " ends_at TEXT NOT NULL,"
        " minutes INTEGER NOT NULL CHECK (minutes > 0),"
        " created_at TEXT NOT NULL,"
        " UNIQUE (work_order_id))",
        "CREATE INDEX rota_assignments_day ON rota_assignments (technician_id, starts_at)",
    ),
)

MIGRATION_11 = Migration(
    version=11,
    name="purchasing",
    statements=(
        "CREATE TABLE suppliers ("
        " id TEXT PRIMARY KEY,"
        " code TEXT NOT NULL UNIQUE CHECK (length(trim(code)) BETWEEN 2 AND 24),"
        " name TEXT NOT NULL CHECK (length(trim(name)) BETWEEN 1 AND 120),"
        " email TEXT,"
        " lead_days INTEGER NOT NULL DEFAULT 7 CHECK (lead_days BETWEEN 0 AND 365),"
        " created_at TEXT NOT NULL,"
        " updated_at TEXT NOT NULL)",
        "CREATE TABLE purchase_orders ("
        " id TEXT PRIMARY KEY,"
        " number TEXT NOT NULL UNIQUE CHECK (length(trim(number)) BETWEEN 2 AND 24),"
        " supplier_id TEXT NOT NULL REFERENCES suppliers (id) ON DELETE RESTRICT,"
        " status TEXT NOT NULL DEFAULT 'draft'"
        " CHECK (status IN ('draft', 'ordered', 'received', 'cancelled')),"
        " ordered_on TEXT,"
        " received_on TEXT,"
        " note TEXT,"
        " created_at TEXT NOT NULL,"
        " updated_at TEXT NOT NULL)",
        "CREATE TABLE purchase_order_lines ("
        " id TEXT PRIMARY KEY,"
        " purchase_order_id TEXT NOT NULL REFERENCES purchase_orders (id) ON DELETE CASCADE,"
        " part_id TEXT NOT NULL REFERENCES parts (id) ON DELETE RESTRICT,"
        " quantity INTEGER NOT NULL CHECK (quantity > 0),"
        " unit_cost_cents INTEGER NOT NULL CHECK (unit_cost_cents >= 0),"
        " position INTEGER NOT NULL)",
        "CREATE INDEX purchase_order_lines_order ON purchase_order_lines (purchase_order_id)",
    ),
)

MIGRATION_12 = Migration(
    version=12,
    name="part_default_supplier",
    statements=(
        "ALTER TABLE parts ADD COLUMN supplier_id TEXT REFERENCES suppliers (id)"
        " ON DELETE SET NULL",
    ),
)

MIGRATION_13 = Migration(
    version=13,
    name="quotes",
    statements=(
        "CREATE TABLE quotes ("
        " id TEXT PRIMARY KEY,"
        " number TEXT NOT NULL UNIQUE CHECK (length(trim(number)) BETWEEN 2 AND 24),"
        " customer_id TEXT NOT NULL REFERENCES customers (id) ON DELETE RESTRICT,"
        " site_id TEXT NOT NULL REFERENCES sites (id) ON DELETE RESTRICT,"
        " status TEXT NOT NULL DEFAULT 'draft'"
        " CHECK (status IN ('draft', 'sent', 'accepted', 'declined')),"
        " valid_until TEXT,"
        " note TEXT,"
        " work_order_id TEXT REFERENCES work_orders (id) ON DELETE SET NULL,"
        " created_at TEXT NOT NULL,"
        " updated_at TEXT NOT NULL)",
        "CREATE TABLE quote_lines ("
        " id TEXT PRIMARY KEY,"
        " quote_id TEXT NOT NULL REFERENCES quotes (id) ON DELETE CASCADE,"
        " kind TEXT NOT NULL CHECK (kind IN ('labour', 'parts')),"
        " description TEXT NOT NULL CHECK (length(trim(description)) BETWEEN 1 AND 200),"
        " quantity INTEGER NOT NULL CHECK (quantity > 0),"
        " unit_price_cents INTEGER NOT NULL CHECK (unit_price_cents >= 0),"
        " amount_cents INTEGER NOT NULL CHECK (amount_cents >= 0),"
        " position INTEGER NOT NULL)",
        "CREATE INDEX quote_lines_quote ON quote_lines (quote_id)",
    ),
)

MIGRATION_14 = Migration(
    version=14,
    name="credit_notes",
    statements=(
        "CREATE TABLE credit_notes ("
        " id TEXT PRIMARY KEY,"
        " number TEXT NOT NULL UNIQUE CHECK (length(trim(number)) BETWEEN 2 AND 24),"
        " invoice_id TEXT NOT NULL REFERENCES invoices (id) ON DELETE RESTRICT,"
        " customer_id TEXT NOT NULL REFERENCES customers (id) ON DELETE RESTRICT,"
        " amount_cents INTEGER NOT NULL CHECK (amount_cents > 0),"
        " reason TEXT NOT NULL CHECK (length(trim(reason)) BETWEEN 1 AND 200),"
        " issued_on TEXT NOT NULL,"
        " created_at TEXT NOT NULL)",
        "CREATE INDEX credit_notes_invoice ON credit_notes (invoice_id)",
    ),
)

MIGRATION_15 = Migration(
    version=15,
    name="callback_jobs",
    statements=(
        "ALTER TABLE work_orders ADD COLUMN follows_up_id TEXT REFERENCES work_orders (id)"
        " ON DELETE SET NULL",
        "CREATE INDEX work_orders_follows_up ON work_orders (follows_up_id)",
    ),
)

MIGRATION_16 = Migration(
    version=16,
    name="quote_revisions",
    statements=(
        "ALTER TABLE quotes ADD COLUMN supersedes_id TEXT REFERENCES quotes (id)"
        " ON DELETE SET NULL",
    ),
)

MIGRATION_17 = Migration(
    version=17,
    name="invoice_sources",
    statements=(
        "ALTER TABLE invoices ADD COLUMN quote_id TEXT REFERENCES quotes (id) ON DELETE SET NULL",
        "CREATE INDEX invoices_quote ON invoices (quote_id)",
        """CREATE TABLE invoice_periods (
            id TEXT PRIMARY KEY,
            invoice_id TEXT NOT NULL REFERENCES invoices (id) ON DELETE CASCADE,
            contract_id TEXT NOT NULL REFERENCES service_contracts (id) ON DELETE RESTRICT,
            period_start TEXT NOT NULL,
            period_end TEXT NOT NULL,
            created_at TEXT NOT NULL
        )""",
        "CREATE INDEX invoice_periods_contract ON invoice_periods (contract_id, period_start)",
    ),
)

MIGRATION_18 = Migration(
    version=18,
    name="credit_note_tax",
    statements=(
        "ALTER TABLE credit_notes ADD COLUMN tax_cents INTEGER NOT NULL DEFAULT 0"
        " CHECK (tax_cents >= 0)",
    ),
)

MIGRATION_19 = Migration(
    version=19,
    name="credit_note_reversal",
    statements=(
        "ALTER TABLE credit_notes ADD COLUMN reversed_at TEXT",
        "ALTER TABLE credit_notes ADD COLUMN reversal_reason TEXT",
    ),
)

MIGRATION_20 = Migration(
    version=20,
    name="invoice_void_day",
    statements=(
        "ALTER TABLE invoices ADD COLUMN voided_at TEXT",
        # A statement read for a past day needs to know whether an invoice had
        # already been taken out of the book by then.
        "UPDATE invoices SET voided_at = updated_at WHERE status = 'void'",
    ),
)

MIGRATION_21 = Migration(
    version=21,
    name="stock_move_cost",
    statements=(
        # What a part cost on the day it moved, kept on the move itself. A
        # valuation read today cannot ask what the part costs today: a price
        # rise would restate stock that was bought last year.
        "ALTER TABLE stock_moves ADD COLUMN unit_cost_cents INTEGER NOT NULL DEFAULT 0"
        " CHECK (unit_cost_cents >= 0)",
        # The best figure an old row can have is the part's cost now, because
        # nothing recorded what it was then. A move written after this migration
        # carries its own.
        "UPDATE stock_moves SET unit_cost_cents = coalesce("
        "(SELECT p.unit_cost_cents FROM parts p WHERE p.id = stock_moves.part_id), 0)",
    ),
)

MIGRATION_22 = Migration(
    version=22,
    name="invoice_line_coverage",
    statements=(
        # The days a line pays for. A year of contract billed on one invoice is
        # earned over the year, not on the day the bill went out, so the line
        # has to say which days it covers.
        "ALTER TABLE invoice_lines ADD COLUMN covers_from TEXT",
        "ALTER TABLE invoice_lines ADD COLUMN covers_to TEXT",
        # Every contract invoice wrote one line and one period row per period,
        # in the same order, so the nth contract-fee line owns the nth period.
        # SQLite will not read the row being updated from inside a subquery that
        # has LIMIT, so the two are paired by counting the rows before each one.
        "UPDATE invoice_lines SET covers_from = (SELECT p.period_start"
        " FROM invoice_periods p WHERE p.invoice_id = invoice_lines.invoice_id"
        " AND (SELECT count(*) FROM invoice_periods q WHERE q.invoice_id = p.invoice_id"
        " AND q.period_start < p.period_start) = (SELECT count(*) FROM invoice_lines l2"
        " WHERE l2.invoice_id = invoice_lines.invoice_id AND l2.kind = 'contract_fee'"
        " AND l2.position < invoice_lines.position)) WHERE kind = 'contract_fee'",
        "UPDATE invoice_lines SET covers_to = (SELECT p.period_end"
        " FROM invoice_periods p WHERE p.invoice_id = invoice_lines.invoice_id"
        " AND (SELECT count(*) FROM invoice_periods q WHERE q.invoice_id = p.invoice_id"
        " AND q.period_start < p.period_start) = (SELECT count(*) FROM invoice_lines l2"
        " WHERE l2.invoice_id = invoice_lines.invoice_id AND l2.kind = 'contract_fee'"
        " AND l2.position < invoice_lines.position)) WHERE kind = 'contract_fee'",
    ),
)

MIGRATION_23 = Migration(
    version=23,
    name="refunds",
    statements=(
        # Money going back to the customer. A credit note says the bill was
        # wrong; a refund says the money left the bank, and the two are not the
        # same record: one changes what is owed, the other changes what is held.
        "CREATE TABLE refunds ("
        " id TEXT PRIMARY KEY,"
        " invoice_id TEXT NOT NULL REFERENCES invoices (id) ON DELETE RESTRICT,"
        " amount_cents INTEGER NOT NULL CHECK (amount_cents > 0),"
        " paid_on TEXT NOT NULL,"
        " method TEXT NOT NULL CHECK (method IN ('bank_transfer', 'card', 'cash', 'cheque')),"
        " reference TEXT,"
        " reason TEXT NOT NULL CHECK (length(trim(reason)) BETWEEN 1 AND 200),"
        " created_at TEXT NOT NULL)",
        "CREATE INDEX refunds_invoice ON refunds (invoice_id)",
    ),
)

MIGRATIONS: tuple[Migration, ...] = (
    MIGRATION_1,
    MIGRATION_2,
    MIGRATION_3,
    MIGRATION_4,
    MIGRATION_5,
    MIGRATION_6,
    MIGRATION_7,
    MIGRATION_8,
    MIGRATION_9,
    MIGRATION_10,
    MIGRATION_11,
    MIGRATION_12,
    MIGRATION_13,
    MIGRATION_14,
    MIGRATION_15,
    MIGRATION_16,
    MIGRATION_17,
    MIGRATION_18,
    MIGRATION_19,
    MIGRATION_20,
    MIGRATION_21,
    MIGRATION_22,
    MIGRATION_23,
    MIGRATION_24,
    MIGRATION_25,
    MIGRATION_26,
)

SCHEMA_VERSION = MIGRATIONS[-1].version
