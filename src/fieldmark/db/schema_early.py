"""The first four migrations: accounts, sites, equipment and the job book.

Kept apart from the later steps so each file stays a readable length; the order
across the two files is the order in ``schema.py``, which is what runs.
"""

from __future__ import annotations

from fieldmark.db.migration import Migration

MIGRATION_1 = Migration(
    version=1,
    name="accounts_sites_and_assets",
    statements=(
        """
        CREATE TABLE audit_log (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            recorded_at TEXT NOT NULL,
            actor TEXT NOT NULL CHECK (length(trim(actor)) > 0),
            action TEXT NOT NULL,
            entity TEXT NOT NULL,
            entity_id TEXT NOT NULL,
            detail TEXT NOT NULL DEFAULT '{}'
        )
        """,
        "CREATE INDEX audit_log_entity ON audit_log (entity, entity_id)",
        """
        CREATE TABLE customers (
            id TEXT PRIMARY KEY,
            code TEXT NOT NULL UNIQUE CHECK (length(trim(code)) BETWEEN 2 AND 24),
            name TEXT NOT NULL CHECK (length(trim(name)) BETWEEN 1 AND 120),
            billing_email TEXT,
            payment_terms_days INTEGER NOT NULL DEFAULT 30
                CHECK (payment_terms_days BETWEEN 0 AND 180),
            tax_exempt INTEGER NOT NULL DEFAULT 0 CHECK (tax_exempt IN (0, 1)),
            notes TEXT,
            created_at TEXT NOT NULL,
            updated_at TEXT NOT NULL
        )
        """,
        """
        CREATE TABLE sites (
            id TEXT PRIMARY KEY,
            customer_id TEXT NOT NULL REFERENCES customers (id) ON DELETE RESTRICT,
            code TEXT NOT NULL CHECK (length(trim(code)) BETWEEN 1 AND 32),
            name TEXT NOT NULL CHECK (length(trim(name)) BETWEEN 1 AND 120),
            timezone TEXT NOT NULL,
            address_line1 TEXT,
            address_line2 TEXT,
            city TEXT,
            region TEXT,
            postal_code TEXT,
            country TEXT NOT NULL DEFAULT '',
            service_window_start TEXT NOT NULL DEFAULT '08:00'
                CHECK (service_window_start GLOB '[0-2][0-9]:[0-5][0-9]'),
            service_window_end TEXT NOT NULL DEFAULT '18:00'
                CHECK (service_window_end GLOB '[0-2][0-9]:[0-5][0-9]'),
            created_at TEXT NOT NULL,
            updated_at TEXT NOT NULL,
            UNIQUE (customer_id, code)
        )
        """,
        "CREATE INDEX sites_customer ON sites (customer_id)",
        """
        CREATE TABLE assets (
            id TEXT PRIMARY KEY,
            site_id TEXT NOT NULL REFERENCES sites (id) ON DELETE RESTRICT,
            code TEXT NOT NULL CHECK (length(trim(code)) BETWEEN 1 AND 32),
            name TEXT NOT NULL CHECK (length(trim(name)) BETWEEN 1 AND 120),
            category TEXT NOT NULL CHECK (length(trim(category)) BETWEEN 1 AND 48),
            manufacturer TEXT,
            model TEXT,
            serial_number TEXT,
            installed_on TEXT,
            warranty_until TEXT,
            criticality TEXT NOT NULL DEFAULT 'normal'
                CHECK (criticality IN ('low', 'normal', 'high', 'critical')),
            status TEXT NOT NULL DEFAULT 'in_service'
                CHECK (status IN ('in_service', 'out_of_service', 'retired')),
            meter_reading INTEGER NOT NULL DEFAULT 0 CHECK (meter_reading >= 0),
            created_at TEXT NOT NULL,
            updated_at TEXT NOT NULL,
            UNIQUE (site_id, code)
        )
        """,
        "CREATE INDEX assets_site ON assets (site_id)",
        """
        CREATE UNIQUE INDEX assets_identity
            ON assets (manufacturer, model, serial_number)
            WHERE serial_number IS NOT NULL AND manufacturer IS NOT NULL AND model IS NOT NULL
        """,
    ),
)

MIGRATION_2 = Migration(
    version=2,
    name="service_contracts",
    statements=(
        """
        CREATE TABLE service_contracts (
            id TEXT PRIMARY KEY,
            customer_id TEXT NOT NULL REFERENCES customers (id) ON DELETE RESTRICT,
            code TEXT NOT NULL CHECK (length(trim(code)) BETWEEN 1 AND 24),
            name TEXT NOT NULL CHECK (length(trim(name)) BETWEEN 1 AND 120),
            coverage TEXT NOT NULL
                CHECK (coverage IN ('labour_only', 'parts_and_labour', 'comprehensive')),
            billing_cadence TEXT NOT NULL
                CHECK (billing_cadence IN ('monthly', 'quarterly', 'annual')),
            price_cents INTEGER NOT NULL CHECK (price_cents >= 0),
            tax_rate_bp INTEGER NOT NULL DEFAULT 0 CHECK (tax_rate_bp BETWEEN 0 AND 10000),
            labour_rate_cents INTEGER NOT NULL CHECK (labour_rate_cents >= 0),
            parts_markup_bp INTEGER NOT NULL DEFAULT 0 CHECK (parts_markup_bp BETWEEN 0 AND 10000),
            starts_on TEXT NOT NULL,
            ends_on TEXT NOT NULL,
            auto_renew INTEGER NOT NULL DEFAULT 0 CHECK (auto_renew IN (0, 1)),
            notice_days INTEGER NOT NULL DEFAULT 30 CHECK (notice_days BETWEEN 0 AND 365),
            status TEXT NOT NULL DEFAULT 'draft'
                CHECK (status IN ('draft', 'active', 'suspended', 'cancelled', 'expired')),
            created_at TEXT NOT NULL,
            updated_at TEXT NOT NULL,
            CHECK (ends_on > starts_on),
            UNIQUE (customer_id, code)
        )
        """,
        "CREATE INDEX service_contracts_customer ON service_contracts (customer_id)",
        "CREATE INDEX service_contracts_status ON service_contracts (status)",
        """
        CREATE TABLE contract_assets (
            contract_id TEXT NOT NULL REFERENCES service_contracts (id) ON DELETE CASCADE,
            asset_id TEXT NOT NULL REFERENCES assets (id) ON DELETE RESTRICT,
            covered_from TEXT NOT NULL,
            PRIMARY KEY (contract_id, asset_id)
        )
        """,
        "CREATE INDEX contract_assets_asset ON contract_assets (asset_id)",
        """
        CREATE TABLE contract_sla_terms (
            contract_id TEXT NOT NULL REFERENCES service_contracts (id) ON DELETE CASCADE,
            priority TEXT NOT NULL CHECK (priority IN ('low', 'normal', 'high', 'critical')),
            response_minutes INTEGER NOT NULL CHECK (response_minutes > 0),
            resolution_minutes INTEGER NOT NULL CHECK (resolution_minutes > 0),
            PRIMARY KEY (contract_id, priority),
            CHECK (resolution_minutes >= response_minutes)
        )
        """,
    ),
)

MIGRATION_3 = Migration(
    version=3,
    name="technicians_and_certifications",
    statements=(
        """
        CREATE TABLE technicians (
            id TEXT PRIMARY KEY,
            code TEXT NOT NULL UNIQUE CHECK (length(trim(code)) BETWEEN 1 AND 24),
            name TEXT NOT NULL CHECK (length(trim(name)) BETWEEN 1 AND 120),
            home_region TEXT,
            daily_capacity_minutes INTEGER NOT NULL DEFAULT 480
                CHECK (daily_capacity_minutes BETWEEN 1 AND 1440),
            status TEXT NOT NULL DEFAULT 'active'
                CHECK (status IN ('active', 'inactive')),
            created_at TEXT NOT NULL,
            updated_at TEXT NOT NULL
        )
        """,
        """
        CREATE TABLE technician_skills (
            technician_id TEXT NOT NULL REFERENCES technicians (id) ON DELETE CASCADE,
            skill TEXT NOT NULL CHECK (length(trim(skill)) BETWEEN 1 AND 48),
            level INTEGER NOT NULL CHECK (level BETWEEN 1 AND 5),
            PRIMARY KEY (technician_id, skill)
        )
        """,
        """
        CREATE TABLE technician_certifications (
            id TEXT PRIMARY KEY,
            technician_id TEXT NOT NULL REFERENCES technicians (id) ON DELETE CASCADE,
            name TEXT NOT NULL CHECK (length(trim(name)) BETWEEN 1 AND 80),
            issuer TEXT,
            issued_on TEXT NOT NULL,
            expires_on TEXT NOT NULL,
            created_at TEXT NOT NULL,
            CHECK (expires_on > issued_on),
            UNIQUE (technician_id, name, issued_on)
        )
        """,
        "CREATE INDEX technician_certifications_technician"
        " ON technician_certifications (technician_id)",
    ),
)

MIGRATION_4 = Migration(
    version=4,
    name="work_orders",
    statements=(
        """
        CREATE TABLE work_orders (
            id TEXT PRIMARY KEY,
            code TEXT NOT NULL UNIQUE CHECK (length(trim(code)) BETWEEN 1 AND 24),
            customer_id TEXT NOT NULL REFERENCES customers (id) ON DELETE RESTRICT,
            site_id TEXT NOT NULL REFERENCES sites (id) ON DELETE RESTRICT,
            asset_id TEXT REFERENCES assets (id) ON DELETE RESTRICT,
            contract_id TEXT REFERENCES service_contracts (id) ON DELETE RESTRICT,
            kind TEXT NOT NULL
                CHECK (kind IN ('corrective', 'preventive', 'inspection', 'installation')),
            priority TEXT NOT NULL CHECK (priority IN ('low', 'normal', 'high', 'critical')),
            status TEXT NOT NULL DEFAULT 'draft'
                CHECK (status IN ('draft', 'scheduled', 'in_progress', 'on_hold',
                                  'completed', 'invoiced', 'cancelled')),
            summary TEXT NOT NULL CHECK (length(trim(summary)) BETWEEN 1 AND 200),
            description TEXT,
            reported_at TEXT NOT NULL,
            scheduled_for TEXT,
            assigned_technician_id TEXT REFERENCES technicians (id) ON DELETE RESTRICT,
            responded_at TEXT,
            completed_at TEXT,
            resolution_note TEXT,
            response_due_at TEXT,
            resolution_due_at TEXT,
            created_at TEXT NOT NULL,
            updated_at TEXT NOT NULL
        )
        """,
        "CREATE INDEX work_orders_status ON work_orders (status)",
        "CREATE INDEX work_orders_site ON work_orders (site_id)",
        "CREATE INDEX work_orders_contract ON work_orders (contract_id)",
        """
        CREATE TABLE work_order_labour (
            id TEXT PRIMARY KEY,
            work_order_id TEXT NOT NULL REFERENCES work_orders (id) ON DELETE CASCADE,
            technician_id TEXT NOT NULL REFERENCES technicians (id) ON DELETE RESTRICT,
            started_at TEXT NOT NULL,
            ended_at TEXT NOT NULL,
            minutes INTEGER NOT NULL CHECK (minutes > 0),
            rate_cents INTEGER NOT NULL CHECK (rate_cents >= 0),
            billable INTEGER NOT NULL DEFAULT 1 CHECK (billable IN (0, 1)),
            note TEXT,
            created_at TEXT NOT NULL,
            CHECK (ended_at > started_at),
            UNIQUE (work_order_id, technician_id, started_at)
        )
        """,
        "CREATE INDEX work_order_labour_technician"
        " ON work_order_labour (technician_id, started_at)",
    ),
)
