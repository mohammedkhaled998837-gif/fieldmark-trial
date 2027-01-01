"""Read-only projections for one dated report connection.

The first correction after the cut holds the working record at the cut.
Temporary views last for this command only. Persistent posting views always
read their original source tables, including both halves of a later reversal.
"""

from __future__ import annotations

from datetime import date, datetime, time
from zoneinfo import ZoneInfo

from fieldmark.clock import FrozenClock, to_utc
from fieldmark.db.store import Store
from fieldmark.domain.sql import fill
from fieldmark.domain.terms import status_on


def at_close(
    store: Store, day: date, *, since: date | None = None, directory: bool = False
) -> None:
    store.clock = FrozenClock(to_utc(datetime.combine(day, time.max, tzinfo=ZoneInfo(store.zone))))
    store.connection.create_function("cut_day", 0, day.isoformat)
    # Retention is also the call sheet for accounts that have never bought.
    store.connection.create_function("include_contacts", 0, lambda: int(directory))
    store.connection.create_function("first_day", 0, lambda: since.isoformat() if since else "")
    for name, column in (
        ("payment_events", "received_on"),
        ("refund_events", "paid_on"),
        ("charges", "issued_on"),
        ("charge_lines", "issued_on"),
        ("credit_events", "issued_on"),
        ("stock_moves", "desk_day(recorded_at)"),
        ("stock_ledger", "desk_day(recorded_at)"),
    ):
        store.execute(
            fill(
                "CREATE TEMP VIEW {name} AS SELECT * FROM main.{name}"
                " WHERE {column} BETWEEN first_day() AND cut_day()",
                name=name,
                column=column,
            )
        )
    store.execute("""CREATE TEMP VIEW corrections AS SELECT * FROM main.corrections
        WHERE issued_on<=cut_day()""")
    store.execute("""CREATE TEMP VIEW work_order_labour AS
        WITH changes AS (SELECT entry_id,previous,row_number() OVER(
          PARTITION BY entry_id ORDER BY id) AS position FROM main.corrections
          WHERE kind='labour' AND issued_on>cut_day())
        SELECT l.id,l.work_order_id,l.technician_id,
          coalesce(json_extract(c.previous,'$.started_at'),l.started_at) AS started_at,
          coalesce(json_extract(c.previous,'$.ended_at'),l.ended_at) AS ended_at,
          coalesce(json_extract(c.previous,'$.minutes'),l.minutes) AS minutes,
          coalesce(json_extract(c.previous,'$.rate_cents'),l.rate_cents) AS rate_cents,
          coalesce(json_extract(c.previous,'$.billable'),l.billable) AS billable,l.note,l.created_at
        FROM main.work_order_labour l LEFT JOIN changes c ON c.entry_id=l.id AND c.position=1""")
    store.execute("""CREATE TEMP VIEW part_reservations AS SELECT r.id,r.work_order_id,r.part_id,
        r.location_id,r.quantity,r.created_at,r.resolved_at,r.sale_cents,r.cost_cents,
        CASE WHEN desk_day(r.resolved_at)>cut_day() THEN 'held' ELSE r.status END AS status,
        coalesce((SELECT json_extract(previous,'$.quantity') FROM main.corrections
          WHERE entry_id=r.id AND issued_on>cut_day() ORDER BY id LIMIT 1),r.fitted) AS fitted
        FROM main.part_reservations r WHERE desk_day(r.created_at)<=cut_day()""")
    store.execute("""CREATE TEMP VIEW credit_notes AS SELECT id,invoice_id,customer_id,number,
        amount_cents,tax_cents,reason,created_at,issued_on,reversal_reason,
        CASE WHEN desk_day(reversed_at)<=cut_day() THEN reversed_at END AS reversed_at
        FROM main.credit_notes WHERE issued_on<=cut_day()""")
    store.execute("""CREATE TEMP VIEW purchase_orders AS
        SELECT id,number,supplier_id,created_at,updated_at,ordered_on,cancelled_at,
          CASE WHEN desk_day(received_on)<=cut_day() THEN received_on END AS received_on,
          CASE WHEN desk_day(cancelled_at)>cut_day() THEN NULL ELSE note END AS note,
          CASE WHEN desk_day(cancelled_at)<=cut_day() THEN 'cancelled'
               WHEN desk_day(received_on)<=cut_day() THEN 'received'
               WHEN ordered_on<=cut_day() THEN 'ordered' ELSE 'draft' END AS status
        FROM main.purchase_orders WHERE ordered_on<=cut_day()
        OR (ordered_on IS NULL AND desk_day(created_at)<=cut_day())""")
    _offers(store)
    _jobs(store)
    _bills(store)
    _catalogue(store, day)
    store.execute("""CREATE TEMP VIEW contract_assets AS
        WITH events AS (
          SELECT entity_id AS contract_id,json_extract(detail,'$.asset_id') AS asset_id,
          json_extract(detail,'$.covered_from') AS covered_from,action,
          row_number() OVER (PARTITION BY entity_id,json_extract(detail,'$.asset_id')
          ORDER BY id DESC) AS pos FROM audit_log
          WHERE action IN ('contract.asset_covered','contract.asset_uncovered')
          AND desk_day(recorded_at)<=cut_day()
        )
        SELECT contract_id,asset_id,covered_from FROM events WHERE pos=1
        AND action='contract.asset_covered' AND covered_from<=cut_day()
        UNION SELECT * FROM main.contract_assets a WHERE a.covered_from<=cut_day()
        AND NOT EXISTS(SELECT 1 FROM events e WHERE e.asset_id=a.asset_id
                        AND e.contract_id=a.contract_id)""")


def _offers(store: Store) -> None:
    store.execute("""CREATE TEMP VIEW quotes AS
        WITH states AS (
          SELECT q.*,coalesce((SELECT json_extract(detail,'$.status') FROM audit_log
            WHERE entity_id=q.id AND action LIKE 'quote.%'
            AND json_extract(detail,'$.status') IS NOT NULL AND desk_day(recorded_at)<=cut_day()
            ORDER BY id DESC LIMIT 1),'draft') AS earlier FROM main.quotes q
            WHERE desk_day(q.created_at)<=cut_day()
        )
        SELECT id,number,customer_id,site_id,valid_until,note,created_at,supersedes_id,
          CASE WHEN desk_day(updated_at)<=cut_day() THEN status ELSE earlier END AS status,
          CASE WHEN desk_day(updated_at)<=cut_day() THEN updated_at ELSE created_at END AS
              updated_at,
          CASE WHEN desk_day(updated_at)<=cut_day() THEN work_order_id END AS work_order_id
        FROM states""")
    store.execute("""CREATE TEMP VIEW suppliers AS SELECT * FROM main.suppliers s
        WHERE desk_day(created_at)<=cut_day()
        OR EXISTS(SELECT 1 FROM purchase_orders o WHERE o.supplier_id=s.id)""")
    store.execute("""CREATE TEMP VIEW assets AS
        SELECT id,site_id,code,name,category,manufacturer,model,serial_number,installed_on,
            warranty_until,criticality,meter_reading,created_at,updated_at,
            CASE WHEN EXISTS(SELECT 1 FROM audit_log WHERE entity_id=a.id
                AND action='asset.status_changed' AND desk_day(recorded_at)>cut_day())
            THEN coalesce((SELECT json_extract(detail,'$.to') FROM audit_log WHERE entity_id=a.id
                AND action='asset.status_changed' AND desk_day(recorded_at)<=cut_day()
                ORDER BY id DESC LIMIT 1),'active') ELSE status END AS status
        FROM main.assets a WHERE desk_day(a.created_at)<=cut_day()
        OR EXISTS(SELECT 1 FROM main.contract_assets ca WHERE ca.asset_id=a.id
                  AND ca.covered_from<=cut_day())""")


def _jobs(store: Store) -> None:
    """Restore the last lifecycle move, even across a later reopen and completion."""
    store.execute("""CREATE TEMP VIEW work_orders AS
        WITH moves AS (
            SELECT entity_id,recorded_at,action,
                CASE WHEN action='work_order.unbilled' THEN 'completed'
                     ELSE json_extract(detail,'$.to') END AS target,
                row_number() OVER(PARTITION BY entity_id ORDER BY id DESC) AS pos
            FROM audit_log WHERE action LIKE 'work_order.%' AND desk_day(recorded_at)<=cut_day()
            AND (json_extract(detail,'$.to') IS NOT NULL OR action='work_order.unbilled')
        )
        SELECT j.id,j.code,j.customer_id,j.site_id,
            CASE WHEN EXISTS (SELECT 1 FROM audit_log WHERE entity_id=j.id
                AND action='work_order.asset_changed' AND desk_day(recorded_at)>cut_day())
            THEN (SELECT json_extract(detail,'$.previous') FROM audit_log WHERE entity_id=j.id
                AND action='work_order.asset_changed' AND desk_day(recorded_at)>cut_day()
                ORDER BY id LIMIT 1) ELSE j.asset_id END AS asset_id,
           j.contract_id,j.kind,j.priority,
           j.summary,j.description,j.reported_at,j.scheduled_for,j.assigned_technician_id,
           j.response_due_at,j.resolution_due_at,j.created_at,j.updated_at,j.follows_up_id,
           j.resolution_note,
           CASE WHEN desk_day(j.responded_at)<=cut_day() THEN j.responded_at END AS responded_at,
           CASE WHEN m.target='invoiced' AND NOT EXISTS(
              SELECT 1 FROM main.invoice_lines l JOIN main.invoices i ON l.invoice_id=i.id
              WHERE l.work_order_id=j.id AND i.issued_on<=cut_day()
              AND (i.voided_at IS NULL OR desk_day(i.voided_at)>cut_day()))
              THEN 'completed'
              ELSE coalesce(m.target,CASE WHEN desk_day(j.updated_at)<=cut_day() THEN j.status
                                 ELSE 'draft' END) END AS status,
           CASE WHEN coalesce(m.target,j.status) IN ('completed','invoiced')
                THEN coalesce((SELECT recorded_at FROM moves WHERE entity_id=j.id
                   AND action='work_order.completed' ORDER BY pos LIMIT 1),j.completed_at)
                END AS completed_at
        FROM main.work_orders j LEFT JOIN moves m ON j.id=m.entity_id AND m.pos=1
        WHERE desk_day(j.created_at)<=cut_day() OR desk_day(j.reported_at)<=cut_day()""")
    store.execute("""CREATE TEMP VIEW customers AS
        SELECT id,code,coalesce((SELECT json_extract(detail,'$.from') FROM audit_log
           WHERE entity_id=c.id AND action='customer.renamed' AND desk_day(recorded_at)>cut_day()
           ORDER BY id LIMIT 1),name) AS name,billing_email,payment_terms_days,tax_exempt,
           notes,created_at,updated_at FROM main.customers c
           WHERE include_contacts() OR desk_day(created_at)<=cut_day()
           OR EXISTS(SELECT 1 FROM work_orders j WHERE j.customer_id=c.id)
           OR EXISTS(SELECT 1 FROM main.invoices i WHERE i.customer_id=c.id
                     AND i.issued_on<=cut_day()) OR EXISTS(SELECT 1 FROM main.service_contracts s
           WHERE s.customer_id=c.id AND s.starts_on<=cut_day())""")


def _bills(store: Store) -> None:
    from fieldmark.domain.billing_reads import OUTSTANDING_CENTS_SQL, SETTLED_CENTS_SQL

    store.execute(
        fill(
            """CREATE TEMP VIEW invoices AS
        WITH balances AS (SELECT i.*,{balance} AS owed,{settled} AS settled FROM main.invoices i
        WHERE i.issued_on<=cut_day())
        SELECT id,number,customer_id,issued_on,due_on,subtotal_cents,tax_cents,total_cents,
        created_at,updated_at,quote_id,labour_tax_bp,labour_covered,parts_markup_bp,parts_covered,
        CASE WHEN desk_day(voided_at)<=cut_day() THEN notes END AS notes,
        CASE WHEN desk_day(voided_at)<=cut_day() THEN voided_at END AS voided_at,
        CASE WHEN desk_day(voided_at)<=cut_day() THEN 'void'
             WHEN owed=0 THEN 'paid'
             WHEN settled>0 THEN 'part_paid' ELSE 'issued' END AS status FROM balances""",
            balance=OUTSTANDING_CENTS_SQL,
            settled=SETTLED_CENTS_SQL,
        )
    )
    store.execute("""CREATE TEMP VIEW invoice_lines AS SELECT l.* FROM main.invoice_lines l
        JOIN invoices i ON i.id=l.invoice_id""")


def _catalogue(store: Store, day: date) -> None:
    def state(subject: str, status: str) -> str:
        return status_on(store, subject, day, status)

    store.connection.create_function("status_at_close", 2, state)
    for table, kind, price in (
        ("parts", "sale", "sell_price_cents"),
        ("service_contracts", "fee", "price_cents"),
        ("technicians", "cost", "cost_rate_cents"),
    ):
        columns = [row.text("name") for row in store.query_all(f"PRAGMA main.table_info({table})")]
        projections = {
            price: fill(
                "coalesce((SELECT cents FROM price_history WHERE subject=b.id"
                " AND kind='{kind}' AND starts_on<=cut_day() ORDER BY starts_on DESC"
                " LIMIT 1),b.{price}) AS {price}",
                kind=kind,
                price=price,
            ),
            "active": "(status_at_close(b.id,CASE WHEN b.active THEN 'active' "
            "ELSE 'retired' END)='active') AS active",
            "status": "status_at_close(b.id,b.status) AS status",
        }
        if table == "service_contracts":
            projections["cancelled_on"] = (
                "CASE WHEN b.cancelled_on<=cut_day() THEN b.cancelled_on END AS cancelled_on"
            )
            projections["status"] = (
                "CASE WHEN b.ends_on<cut_day() AND status_at_close(b.id,b.status)"
                " IN ('active','suspended') THEN 'expired' "
                "ELSE status_at_close(b.id,b.status) END AS status"
            )
        select = ", ".join(projections.get(name, "b." + name) for name in columns)
        store.execute(
            fill(
                "CREATE TEMP VIEW {table} AS SELECT {select} FROM main.{table} b"
                " WHERE desk_day(b.created_at)<=cut_day(){term}",
                term={
                    "service_contracts": " OR b.starts_on<=cut_day()",
                    "parts": " OR EXISTS(SELECT 1 FROM stock_moves m WHERE m.part_id=b.id)",
                    "technicians": " OR EXISTS(SELECT 1 FROM work_order_labour l "
                    "WHERE l.technician_id=b.id AND desk_day(l.started_at)<=cut_day())",
                }[table],
                table=table,
                select=select,
            )
        )
