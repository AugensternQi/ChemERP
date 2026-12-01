from decimal import Decimal

from sqlalchemy import func, select, text

from app.db import SessionLocal
from tests.conftest import idem


def D(x) -> Decimal:
    return Decimal(str(x))


def mk_supplier(T, name="江苏某化工有限公司", code="S001", terms=30):
    return T["admin"].ok("post", "/api/suppliers", {"code": code, "name": name, "payment_terms_days": terms})


def mk_customer(T, name="浙江某新材料有限公司", code="C001", credit_limit="0", terms=30, salesperson_id=None):
    return T["admin"].ok("post", "/api/customers", {"code": code, "name": name, "credit_limit": credit_limit,
                                                    "payment_terms_days": terms, "salesperson_id": salesperson_id})


def mk_product(T, code="P001", name="冰醋酸", cas="64-19-7", unit="kg"):
    return T["admin"].ok("post", "/api/products", {"code": code, "name": name, "cas_no": cas, "base_unit": unit,
                                                   "package_unit": "桶", "package_size": "25",
                                                   "purchase_price": "4.2", "sale_price": "5.5"})


def mk_po(T, supplier_id, lines, approve=True, user="purchaser"):
    po = T[user].ok("post", "/api/purchase-orders", {"supplier_id": supplier_id, "lines": lines}, idem=idem())
    if approve:
        po = T["manager"].ok("post", f"/api/purchase-orders/{po['id']}/approve")
    return po


def receive(T, po, qtys, wh=None, batch="", key=None):
    lines = [{"order_line_id": l["id"], "qty": str(q), "batch_no": batch} for l, q in zip(po["lines"], qtys) if q]
    return T["warehouse"].ok("post", f"/api/purchase-orders/{po['id']}/receipts",
                             {"warehouse_id": wh or T["wh"], "lines": lines}, idem=key or idem())


def mk_so(T, customer_id, lines, approve=True, user="sales"):
    so = T[user].ok("post", "/api/sales-orders", {"customer_id": customer_id, "lines": lines}, idem=idem())
    if approve:
        so = T["manager"].ok("post", f"/api/sales-orders/{so['id']}/approve")
    return so


def ship(T, so, qtys, wh=None, key=None):
    lines = [{"order_line_id": l["id"], "qty": str(q)} for l, q in zip(so["lines"], qtys) if q]
    sh = T["warehouse"].ok("post", f"/api/sales-orders/{so['id']}/shipments",
                           {"warehouse_id": wh or T["wh"], "lines": lines}, idem=key or idem())
    assert "cost_amount" not in sh  # warehouse role must not see cost
    return T["manager"].ok("get", f"/api/sales-shipments/{sh['id']}")


def stock(T, product_id) -> Decimal:
    items = T["admin"].ok("get", "/api/inventory/summary", q=None)["items"]
    for it in items:
        if it["product_id"] == product_id:
            return D(it["qty"])
    return D(0)


def stock_row(T, product_id) -> dict:
    for it in T["admin"].ok("get", "/api/inventory/summary", page_size=500)["items"]:
        if it["product_id"] == product_id:
            return it
    raise AssertionError("product not found")


def balance(T, kind, party_id) -> Decimal:
    for it in T["finance"].ok("get", "/api/finance/summary", kind=kind, page_size=500)["items"]:
        if it["party_id"] == party_id:
            return D(it["balance"])
    return D(0)


def check_invariants(tenant_id: int):
    """Core ledger invariants that must hold after any sequence of postings."""
    db = SessionLocal()
    try:
        # 1. every balance row equals the sum of its movements (qty and value)
        bad = db.execute(text("""
            SELECT b.id FROM inventory_balances b
            LEFT JOIN (SELECT warehouse_id, product_id, batch_no, SUM(qty) q, SUM(amount) a
                       FROM inventory_movements WHERE tenant_id=:t GROUP BY 1,2,3) m
              ON m.warehouse_id=b.warehouse_id AND m.product_id=b.product_id AND m.batch_no=b.batch_no
            WHERE b.tenant_id=:t AND (b.qty <> COALESCE(m.q,0) OR b.amount <> COALESCE(m.a,0))"""),
            {"t": tenant_id}).all()
        assert not bad, f"balance/movement mismatch: {bad}"
        # 2. zero-qty rows carry zero value
        assert not db.execute(text("SELECT id FROM inventory_balances WHERE tenant_id=:t AND qty=0 AND amount<>0"),
                              {"t": tenant_id}).all()
        # 3. item settled amounts equal their allocations
        bad = db.execute(text("""
            SELECT i.id FROM open_items i
            LEFT JOIN (SELECT item_id, SUM(amount) s FROM allocations WHERE reversed_at IS NULL GROUP BY 1) a ON a.item_id=i.id
            LEFT JOIN (SELECT credit_item_id, SUM(amount) s FROM allocations
                       WHERE credit_item_id IS NOT NULL AND reversed_at IS NULL GROUP BY 1) c
              ON c.credit_item_id=i.id
            WHERE i.tenant_id=:t AND i.settled_amount <> COALESCE(a.s,0) - COALESCE(c.s,0)"""), {"t": tenant_id}).all()
        assert not bad, f"open item settled mismatch: {bad}"
        # 4. payment allocated amounts equal their allocations
        bad = db.execute(text("""
            SELECT p.id FROM payments p LEFT JOIN (SELECT payment_id, SUM(amount) s FROM allocations
              WHERE payment_id IS NOT NULL AND reversed_at IS NULL GROUP BY 1) a ON a.payment_id=p.id
            WHERE p.tenant_id=:t AND p.allocated_amount <> COALESCE(a.s,0)"""), {"t": tenant_id}).all()
        assert not bad, f"payment allocation mismatch: {bad}"
        # 5. per-party: items - payments == outstanding - unallocated
        for kind, col, pk in (("AR", "customer_id", "receipt"), ("AP", "supplier_id", "payment")):
            rows = db.execute(text(f"""
                SELECT x.pid, COALESCE(i.amt,0) - COALESCE(p.amt,0), COALESCE(i.os,0) - COALESCE(p.un,0)
                FROM (SELECT {col} pid FROM open_items WHERE tenant_id=:t AND kind=:k
                      UNION SELECT {col} FROM payments WHERE tenant_id=:t AND kind=:pk AND voided_at IS NULL) x
                LEFT JOIN (SELECT {col} pid, SUM(amount) amt, SUM(amount-settled_amount) os FROM open_items
                           WHERE tenant_id=:t AND kind=:k GROUP BY 1) i ON i.pid=x.pid
                LEFT JOIN (SELECT {col} pid, SUM(amount) amt, SUM(amount-allocated_amount) un FROM payments
                           WHERE tenant_id=:t AND kind=:pk AND voided_at IS NULL GROUP BY 1) p ON p.pid=x.pid"""),
                {"t": tenant_id, "k": kind, "pk": pk}).all()
            for pid, b1, b2 in rows:
                assert b1 == b2, f"{kind} party {pid}: balance {b1} != outstanding-unallocated {b2}"
        # 5b. voided payments carry no active allocations
        assert not db.execute(text("""SELECT p.id FROM payments p JOIN allocations a ON a.payment_id=p.id
            WHERE p.tenant_id=:t AND p.voided_at IS NOT NULL AND a.reversed_at IS NULL"""), {"t": tenant_id}).all()
        # 5c. invoiced amounts equal valid invoice lines; invoice totals equal their lines
        bad = db.execute(text("""
            SELECT i.id FROM open_items i LEFT JOIN (SELECT l.item_id, SUM(l.amount) s FROM invoice_lines l
              JOIN invoices v ON v.id=l.invoice_id WHERE v.voided_at IS NULL GROUP BY 1) x ON x.item_id=i.id
            LEFT JOIN opening_balances o ON (i.source_type IN ('opening','opening_void') AND o.id=i.source_id)
            WHERE i.tenant_id=:t AND i.invoiced_amount <> COALESCE(x.s,0)
              + CASE i.source_type WHEN 'opening' THEN o.invoiced_amount WHEN 'opening_void' THEN -o.invoiced_amount
                ELSE 0 END"""), {"t": tenant_id}).all()
        assert not bad, f"invoiced mismatch: {bad}"
        bad = db.execute(text("""SELECT v.id FROM invoices v JOIN (SELECT invoice_id, SUM(amount) s FROM invoice_lines
            GROUP BY 1) l ON l.invoice_id=v.id WHERE v.tenant_id=:t AND v.total_amount <> l.s"""), {"t": tenant_id}).all()
        assert not bad, f"invoice total mismatch: {bad}"
        # 6. order line fulfilment counters equal posted document lines
        bad = db.execute(text("""
            SELECT l.id FROM sales_order_lines l LEFT JOIN (SELECT order_line_id, SUM(qty) q FROM sales_shipment_lines
              GROUP BY 1) s ON s.order_line_id=l.id WHERE l.tenant_id=:t AND l.shipped_qty <> COALESCE(s.q,0)"""),
            {"t": tenant_id}).all()
        assert not bad
        bad = db.execute(text("""
            SELECT l.id FROM purchase_order_lines l LEFT JOIN (SELECT order_line_id, SUM(qty) q FROM purchase_receipt_lines
              GROUP BY 1) s ON s.order_line_id=l.id WHERE l.tenant_id=:t AND l.received_qty <> COALESCE(s.q,0)"""),
            {"t": tenant_id}).all()
        assert not bad
        for t, lt, col in (("sales_order_lines", "sales_shipment_lines", "settled_qty"),
                           ("purchase_order_lines", "purchase_receipt_lines", "settled_qty")):
            bad = db.execute(text(f"""SELECT l.id FROM {t} l LEFT JOIN (SELECT order_line_id, SUM(settle_qty) q FROM {lt}
                GROUP BY 1) s ON s.order_line_id=l.id WHERE l.tenant_id=:t AND l.{col} <> COALESCE(s.q,0)"""),
                {"t": tenant_id}).all()
            assert not bad, f"{t} settled_qty mismatch {bad}"
        # 7. charges: document totals equal their charges; each charge has an open item of the same amount
        q = lambda sql: db.execute(text(sql), {"t": tenant_id}).all()  # noqa: E731
        assert not q("""SELECT s.id FROM sales_shipments s LEFT JOIN (SELECT doc_id,
              SUM(amount) FILTER (WHERE supplier_id IS NOT NULL) p, SUM(amount) FILTER (WHERE customer_id IS NOT NULL) c
              FROM doc_charges WHERE doc_type='sales_shipment' GROUP BY 1) x ON x.doc_id=s.id
            WHERE s.tenant_id=:t AND (s.charge_amount <> COALESCE(x.p,0) OR s.customer_charge_amount <> COALESCE(x.c,0))""")
        assert not q("""SELECT a.id FROM cost_adjustments a LEFT JOIN (SELECT doc_id,
              SUM(amount) FILTER (WHERE supplier_id IS NOT NULL) p, SUM(amount) FILTER (WHERE customer_id IS NOT NULL) c
              FROM doc_charges WHERE doc_type='cost_adjustment' GROUP BY 1) x ON x.doc_id=a.id
            WHERE a.tenant_id=:t AND (a.total_amount <> COALESCE(x.p,0) OR a.customer_amount <> COALESCE(x.c,0))""")
        assert not q("""SELECT c.id FROM doc_charges c LEFT JOIN open_items i ON i.id=c.item_id
            WHERE c.tenant_id=:t AND (i.id IS NULL OR i.amount <> c.amount
              OR (c.customer_id IS NOT NULL AND (i.kind <> 'AR' OR i.customer_id <> c.customer_id))
              OR (c.supplier_id IS NOT NULL AND (i.kind <> 'AP' OR i.supplier_id <> c.supplier_id)))""")
        # 8. receipt cost adjustments: lines split exactly; stock part equals the value-only movements
        assert not q("""SELECT a.id FROM cost_adjustments a LEFT JOIN (SELECT adjustment_id, SUM(amount) s,
              SUM(inventory_amount) i, SUM(cogs_amount) c FROM cost_adjustment_lines GROUP BY 1) l ON l.adjustment_id=a.id
            WHERE a.tenant_id=:t AND a.doc_type='purchase_receipt' AND (a.total_amount <> COALESCE(l.s,0)
              OR a.inventory_amount <> COALESCE(l.i,0) OR a.cogs_amount <> COALESCE(l.c,0))""")
        assert not q("""SELECT l.id FROM cost_adjustment_lines l LEFT JOIN inventory_movements m
              ON m.source_type='cost_adjustment' AND m.source_line_id=l.id
            WHERE l.tenant_id=:t AND l.inventory_amount <> COALESCE(m.amount,0)""")
        # 8b. transfers move value without creating or losing any; reservations stay within bounds
        assert not q("""SELECT source_id FROM inventory_movements WHERE tenant_id=:t
            AND source_type IN ('stock_transfer_out','stock_transfer_in') GROUP BY source_id
            HAVING SUM(amount) <> 0 OR SUM(qty) <> 0""")
        assert not q("""SELECT r.id FROM stock_reservations r JOIN sales_order_lines l ON l.id=r.sales_order_line_id
            WHERE r.tenant_id=:t AND r.released_at IS NULL AND r.consumed_qty >= r.qty""")
        # 9. nothing remains in a virtual (direct-ship) warehouse
        assert not q("""SELECT b.id FROM inventory_balances b JOIN warehouses w ON w.id=b.warehouse_id
            WHERE b.tenant_id=:t AND w.is_virtual AND (b.qty <> 0 OR b.amount <> 0)""")
    finally:
        db.close()
