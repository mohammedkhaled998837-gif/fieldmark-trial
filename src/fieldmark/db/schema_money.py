"""Dated job corrections, price schedules and signed postings."""

from fieldmark.db.migration import Migration

MIGRATION_24 = Migration(
    version=24,
    name="dated_postings",
    statements=(
        "ALTER TABLE purchase_orders ADD COLUMN cancelled_at TEXT",
        """UPDATE purchase_orders SET cancelled_at=(SELECT recorded_at FROM audit_log
        WHERE entity_id=purchase_orders.id AND action='purchase_order.cancelled'
        ORDER BY id DESC LIMIT 1) WHERE status='cancelled'""",
        "ALTER TABLE invoices ADD COLUMN labour_tax_bp INTEGER",
        "ALTER TABLE invoices ADD COLUMN labour_covered INTEGER",
        "ALTER TABLE invoices ADD COLUMN parts_markup_bp INTEGER",
        "ALTER TABLE invoices ADD COLUMN parts_covered INTEGER",
        "ALTER TABLE invoice_lines ADD COLUMN reservation_id TEXT REFERENCES part_reservations(id)",
        "ALTER TABLE part_reservations ADD COLUMN fitted INTEGER CHECK(fitted>=0)",
        "ALTER TABLE part_reservations ADD COLUMN sale_cents INTEGER",
        "ALTER TABLE part_reservations ADD COLUMN cost_cents INTEGER",
        """UPDATE invoices SET voided_at=(SELECT recorded_at FROM audit_log
        WHERE entity_id=invoices.id AND action='invoice.voided' ORDER BY id DESC LIMIT 1)
        WHERE status='void' AND voided_at IS NULL""",
        """UPDATE credit_notes SET reversed_at=(SELECT recorded_at FROM audit_log
        WHERE entity_id=credit_notes.id AND action='invoice.credit_reversed'
        ORDER BY id DESC LIMIT 1) WHERE reversed_at IS NULL""",
        """UPDATE work_orders SET status='completed' WHERE status='invoiced'
        AND EXISTS(SELECT 1 FROM invoice_lines l WHERE l.work_order_id=work_orders.id)
        AND NOT EXISTS(SELECT 1 FROM invoice_lines l JOIN invoices i ON i.id=l.invoice_id
        WHERE l.work_order_id=work_orders.id AND i.status!='void')""",
        """CREATE TABLE price_history(
       subject TEXT NOT NULL, kind TEXT NOT NULL, starts_on TEXT NOT NULL,
       cents INTEGER NOT NULL CHECK(cents>=0), PRIMARY KEY(subject,kind,starts_on))""",
        """INSERT OR REPLACE INTO price_history
       SELECT entity_id,'fee',CASE action WHEN 'contract.repriced' THEN
           json_extract(detail,'$.from')
       ELSE '' END,coalesce(json_extract(detail,'$.price'),json_extract(detail,'$.price_cents'))
       FROM audit_log WHERE action IN ('contract.created','contract.repriced')
       AND json_valid(detail) AND coalesce(json_extract(detail,'$.price'),
       json_extract(detail,'$.price_cents')) IS NOT NULL ORDER BY id""",
        """INSERT OR REPLACE INTO price_history
        SELECT entity_id,'cost',migration_day(recorded_at),json_extract(detail,'$.cost_rate_cents')
        FROM audit_log WHERE action='technician.cost_rate_changed' AND json_valid(detail)
        AND json_extract(detail,'$.cost_rate_cents') IS NOT NULL ORDER BY id""",
        """INSERT OR IGNORE INTO price_history
        SELECT subject,'cost','',0 FROM price_history WHERE kind='cost'""",
        """UPDATE part_reservations SET sale_cents=(SELECT sell_price_cents FROM parts
            WHERE parts.id=part_reservations.part_id) WHERE status='issued'""",
        """CREATE TABLE corrections(
        id INTEGER PRIMARY KEY, work_order_id TEXT NOT NULL REFERENCES work_orders(id),
        invoice_id TEXT REFERENCES invoices(id), entry_id TEXT NOT NULL, kind TEXT NOT NULL,
        previous TEXT NOT NULL, replacement TEXT NOT NULL, reason TEXT NOT NULL,
        actor TEXT NOT NULL, recorded_at TEXT NOT NULL, issued_on TEXT NOT NULL,
        amount_cents INTEGER NOT NULL, tax_cents INTEGER NOT NULL, tax_rate_bp INTEGER NOT NULL,
        due_on TEXT, quantity INTEGER NOT NULL, move_id TEXT UNIQUE REFERENCES stock_moves(id))""",
        "CREATE INDEX corrections_invoice ON corrections(invoice_id,issued_on)",
        "CREATE INDEX corrections_entry ON corrections(entry_id,issued_on)",
        """CREATE VIEW labour_postings AS
        WITH original AS (
          SELECT l.*, (SELECT previous FROM corrections WHERE entry_id=l.id
                    ORDER BY id LIMIT 1) AS first_entry FROM work_order_labour l
        ), moves AS (
          SELECT id,work_order_id,technician_id,
            coalesce(json_extract(first_entry,'$.started_at'),started_at) AS posted,
            coalesce(json_extract(first_entry,'$.started_at'),started_at) AS worked,
            coalesce(json_extract(first_entry,'$.minutes'),minutes) AS minutes,
            coalesce(json_extract(first_entry,'$.rate_cents'),rate_cents) AS rate_cents,
            coalesce(json_extract(first_entry,'$.billable'),billable) AS billable FROM original
          UNION ALL SELECT entry_id,work_order_id,json_extract(previous,'$.technician_id'),
            recorded_at,json_extract(previous,'$.started_at'),-json_extract(previous,'$.minutes'),
            json_extract(previous,'$.rate_cents'),json_extract(previous,'$.billable')
            FROM corrections WHERE kind='labour'
          UNION ALL SELECT entry_id,work_order_id,json_extract(replacement,'$.technician_id'),
            recorded_at,json_extract(replacement,'$.started_at'),
            json_extract(replacement,'$.minutes'),json_extract(replacement,'$.rate_cents'),
            json_extract(replacement,'$.billable') FROM corrections WHERE kind='labour')
        SELECT m.*,m.posted AS started_at,
          coalesce((SELECT cents FROM price_history WHERE subject=m.technician_id
            AND kind='cost' AND starts_on<=desk_day(m.worked) ORDER BY starts_on DESC LIMIT 1),
            t.cost_rate_cents) AS cost_rate_cents
        FROM moves m JOIN technicians t ON t.id=m.technician_id""",
        """CREATE VIEW charge_lines AS
        SELECT l.invoice_id,i.customer_id,i.issued_on,l.work_order_id,l.contract_id,l.kind,
        l.description,l.quantity,l.amount_cents,l.tax_rate_bp,
        (l.amount_cents*l.tax_rate_bp+5000)/10000 AS tax_cents,
        l.covers_from,l.covers_to,'issue' AS event
        FROM invoice_lines l JOIN invoices i ON i.id=l.invoice_id WHERE i.issued_on IS NOT NULL
        UNION ALL SELECT l.invoice_id,i.customer_id,desk_day(i.voided_at),l.work_order_id,
        l.contract_id,l.kind,l.description,-l.quantity,-l.amount_cents,l.tax_rate_bp,
        -((l.amount_cents*l.tax_rate_bp+5000)/10000),l.covers_from,l.covers_to,'void'
        FROM invoice_lines l JOIN invoices i ON i.id=l.invoice_id
        WHERE i.issued_on IS NOT NULL AND i.voided_at IS NOT NULL
        UNION ALL SELECT a.invoice_id,i.customer_id,a.issued_on,a.work_order_id,NULL,a.kind,
        coalesce(l.description,(SELECT p.sku||' '||p.name FROM part_reservations r
         JOIN parts p ON p.id=r.part_id WHERE
             r.id=a.entry_id),a.reason),a.quantity,a.amount_cents,a.tax_rate_bp,a.tax_cents,
        NULL,NULL,'correction'
        FROM corrections a JOIN invoices i ON i.id=a.invoice_id
        LEFT JOIN invoice_lines l ON l.invoice_id=a.invoice_id AND l.reservation_id=a.entry_id
        WHERE a.amount_cents!=0 OR a.tax_cents!=0
        UNION ALL SELECT a.invoice_id,i.customer_id,desk_day(i.voided_at),a.work_order_id,
        NULL,a.kind,coalesce(l.description,(SELECT p.sku||' '||p.name FROM part_reservations r
         JOIN parts p ON p.id=r.part_id WHERE
             r.id=a.entry_id),a.reason),-a.quantity,-a.amount_cents,
        a.tax_rate_bp,-a.tax_cents,NULL,NULL,'void'
        FROM corrections a JOIN invoices i ON i.id=a.invoice_id
        LEFT JOIN invoice_lines l ON l.invoice_id=a.invoice_id AND l.reservation_id=a.entry_id
        WHERE i.voided_at IS NOT NULL AND (a.amount_cents!=0 OR a.tax_cents!=0)""",
        """CREATE VIEW charges AS SELECT invoice_id AS id,customer_id,issued_on,event,
       sum(amount_cents) AS subtotal_cents,sum(tax_cents) AS tax_cents,
       sum(amount_cents+tax_cents) AS total_cents
       FROM charge_lines GROUP BY invoice_id,issued_on,event""",
        """CREATE VIEW credit_events AS SELECT invoice_id,customer_id,number,issued_on,
       amount_cents,tax_cents,reason FROM credit_notes
       UNION ALL SELECT invoice_id,customer_id,number,desk_day(reversed_at),
       -amount_cents,-tax_cents,reversal_reason FROM credit_notes WHERE reversed_at IS NOT NULL""",
    ),
)


MIGRATION_25 = Migration(
    version=25,
    name="cash_reversals",
    statements=(
        """CREATE TABLE cash_reversals(
        payment_id TEXT UNIQUE REFERENCES payments(id),
        refund_id TEXT UNIQUE REFERENCES refunds(id),
        reversed_on TEXT NOT NULL,reason TEXT NOT NULL,actor TEXT NOT NULL,
        recorded_at TEXT NOT NULL,
        CHECK ((payment_id IS NULL) != (refund_id IS NULL)))""",
        """CREATE VIEW payment_events AS
        SELECT id,invoice_id,received_on,amount_cents,method,reference,
        NULL AS reason FROM payments
        UNION ALL SELECT p.id,p.invoice_id,r.reversed_on,-p.amount_cents,p.method,
        p.reference,r.reason FROM payments p JOIN cash_reversals r ON r.payment_id=p.id""",
        """CREATE VIEW refund_events AS
        SELECT id,invoice_id,paid_on,amount_cents,method,reference,reason FROM refunds
        UNION ALL SELECT p.id,p.invoice_id,r.reversed_on,-p.amount_cents,p.method,
        p.reference,r.reason FROM refunds p JOIN cash_reversals r ON r.refund_id=p.id""",
        """CREATE VIEW cash_entries AS
        SELECT 'payment' AS kind,id,invoice_id,received_on AS day,amount_cents,method,reference,
        r.reversed_on FROM payments LEFT JOIN cash_reversals r ON r.payment_id=payments.id
        UNION ALL
        SELECT 'refund',id,invoice_id,paid_on,amount_cents,method,reference,r.reversed_on
        FROM refunds LEFT JOIN cash_reversals r ON r.refund_id=refunds.id""",
        "CREATE INDEX payments_reference ON payments(reference)",
        "CREATE INDEX refunds_reference ON refunds(reference)",
    ),
)


MIGRATION_26 = Migration(
    version=26,
    name="job_income_and_shelf_value",
    statements=(
        """UPDATE invoice_lines SET work_order_id=(
           SELECT q.work_order_id FROM invoices i JOIN quotes q ON q.id=i.quote_id
           WHERE i.id=invoice_lines.invoice_id)
           WHERE work_order_id IS NULL AND invoice_id IN
           (SELECT id FROM invoices WHERE quote_id IS NOT NULL)""",
        """UPDATE work_orders SET status='invoiced' WHERE status='completed' AND id IN
           (SELECT q.work_order_id FROM quotes q JOIN invoices i
            ON q.id=i.quote_id WHERE i.status!='void')""",
        "ALTER TABLE service_contracts ADD COLUMN cancelled_on TEXT",
        """UPDATE service_contracts SET cancelled_on=(
           SELECT migration_day(recorded_at) FROM audit_log
           WHERE entity_id=service_contracts.id AND action='contract.cancelled'
           ORDER BY id DESC LIMIT 1) WHERE status='cancelled'
           AND EXISTS (SELECT 1 FROM audit_log WHERE entity_id=service_contracts.id
           AND action='contract.active')""",
        "ALTER TABLE stock_moves ADD COLUMN extended_cents INTEGER",
        # Older moves retain their original quantity times cost, including rounding.
        """ALTER TABLE stock_moves ADD COLUMN value_cents INTEGER GENERATED ALWAYS AS
           (coalesce(extended_cents,quantity*unit_cost_cents)) VIRTUAL""",
        """CREATE TABLE fitting_costs (
           id INTEGER PRIMARY KEY,reservation_id TEXT NOT NULL REFERENCES part_reservations(id),
           units INTEGER NOT NULL CHECK(units>=0),cost INTEGER NOT NULL CHECK(cost>=0))""",
        """INSERT INTO fitting_costs(reservation_id,units,cost)
           SELECT id,coalesce(fitted,quantity),
            coalesce(fitted,quantity)*coalesce(cost_cents,
               (SELECT m.unit_cost_cents FROM stock_moves m WHERE m.kind='issue'
                AND m.work_order_id=r.work_order_id AND m.part_id=r.part_id
                AND m.location_id=r.location_id ORDER BY m.recorded_at LIMIT 1),0)
           FROM part_reservations r WHERE status='issued'""",
        """CREATE TABLE receipt_changes(
           id INTEGER PRIMARY KEY,receipt_id TEXT NOT NULL REFERENCES stock_moves(id),
           quantity INTEGER NOT NULL CHECK(quantity>=0),cost INTEGER NOT NULL CHECK(cost>=0),
           delta_units INTEGER NOT NULL,delta_value INTEGER NOT NULL,
           recorded_at TEXT NOT NULL,reason TEXT NOT NULL)""",
        "CREATE INDEX receipt_history ON receipt_changes(receipt_id,id)",
        "CREATE INDEX fitting_history ON fitting_costs(reservation_id,id)",
        # Preserve each recorded move. A zero-unit residue cannot become part
        # of the cost of the next delivery, so isolate it on the upgrade day.
        """CREATE TABLE empty_shelf_residues AS
           SELECT part_id,location_id,sum(value_cents) AS residue FROM stock_moves
           GROUP BY part_id,location_id HAVING sum(quantity)=0 AND sum(value_cents)<>0""",
        """CREATE VIEW stock_ledger AS
           SELECT id,part_id,location_id,kind,quantity,unit_cost_cents,value_cents,
              work_order_id,recorded_at,note FROM stock_moves
           UNION ALL SELECT 'revision_'||r.id,m.part_id,m.location_id,'receipt_change',
              r.delta_units,r.cost,r.delta_value,NULL,r.recorded_at,r.reason
           FROM receipt_changes r JOIN stock_moves m ON m.id=r.receipt_id
           UNION ALL SELECT 'opening_'||s.rowid,s.part_id,s.location_id,'opening_balance',
              0,0,-s.residue,NULL,v.applied_at,'Residual cost on an empty shelf'
           FROM empty_shelf_residues s JOIN schema_migrations v ON v.version=26""",
        """CREATE VIEW current_receipts AS
           SELECT m.id,m.part_id,m.location_id,m.recorded_at,
              coalesce(r.quantity,m.quantity) AS units,coalesce(r.cost,m.unit_cost_cents) AS cost
           FROM stock_moves m LEFT JOIN receipt_changes r ON r.id=(
               SELECT max(id) FROM receipt_changes WHERE receipt_id=m.id)
           WHERE m.kind='receipt'""",
    ),
)
