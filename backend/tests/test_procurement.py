"""Sales-linked purchasing (以销定采) and supplier direct shipment (直发)."""
from concurrent.futures import ThreadPoolExecutor

from fastapi.testclient import TestClient

from app.main import app
from tests.conftest import Api, idem
from tests.helpers import D, balance, check_invariants, mk_customer, mk_po, mk_product, mk_so, mk_supplier, receive, stock_row


def test_suggestions_and_linked_purchase_order(T):
    sup, cust = mk_supplier(T), mk_customer(T)
    a, b = mk_product(T, "PA", "甲醇", "67-56-1"), mk_product(T, "PB", "乙醇", "64-17-5")
    receive(T, mk_po(T, sup["id"], [{"product_id": a["id"], "qty": "300", "unit_price": "2.5"}]), [300])
    so = mk_so(T, cust["id"], [{"product_id": a["id"], "qty": "1000", "unit_price": "3"},
                               {"product_id": b["id"], "qty": "200", "unit_price": "8"}])
    sug = {l["product_id"]: l for l in T["purchaser"].ok("get", f"/api/sales-orders/{so['id']}/procurement")["lines"]}
    assert D(sug[a["id"]]["free_stock"]) == 300 and D(sug[a["id"]]["suggested_qty"]) == 700
    assert sug[a["id"]]["last_supplier_id"] == sup["id"] and D(sug[a["id"]]["last_price"]) == D("2.5")
    assert D(sug[b["id"]]["suggested_qty"]) == 200
    po = T["purchaser"].ok("post", f"/api/sales-orders/{so['id']}/purchase-orders", {"supplier_id": sup["id"], "lines": [
        {"sales_order_line_id": so["lines"][0]["id"], "qty": "700", "unit_price": "2.5"}]}, idem=idem())
    assert po["status"] == "draft" and po["sales_order_doc_no"] == so["doc_no"] and not po["direct_ship"]
    assert po["lines"][0]["sales_order_line_id"] == so["lines"][0]["id"]
    sug = {l["product_id"]: l for l in T["purchaser"].ok("get", f"/api/sales-orders/{so['id']}/procurement")["lines"]}
    assert D(sug[a["id"]]["linked_po_qty"]) == 700 and D(sug[a["id"]]["suggested_qty"]) == 0
    assert T["purchaser"].get(f"/api/sales-orders/{so['id']}").status_code == 403  # no access to selling prices
    d = T["manager"].ok("get", f"/api/sales-orders/{so['id']}")
    assert [p["doc_no"] for p in d["linked_purchase_orders"]] == [po["doc_no"]]
    # rules
    other = mk_so(T, cust["id"], [{"product_id": a["id"], "qty": "1", "unit_price": "1"}])
    assert T["purchaser"].post(f"/api/sales-orders/{so['id']}/purchase-orders", {"supplier_id": sup["id"], "lines": [
        {"sales_order_line_id": other["lines"][0]["id"], "qty": "1", "unit_price": "1"}]}).status_code == 400
    draft = mk_so(T, cust["id"], [{"product_id": a["id"], "qty": "1", "unit_price": "1"}], approve=False)
    assert T["purchaser"].post(f"/api/sales-orders/{draft['id']}/purchase-orders", {"supplier_id": sup["id"], "lines": [
        {"sales_order_line_id": draft["lines"][0]["id"], "qty": "1", "unit_price": "1"}]}).status_code == 409
    assert T["sales"].post(f"/api/sales-orders/{so['id']}/purchase-orders", {"supplier_id": sup["id"], "lines": [
        {"sales_order_line_id": so["lines"][0]["id"], "qty": "1", "unit_price": "1"}]}).status_code == 403
    # the virtual warehouse never shows in normal warehouse lists
    assert all(w["code"] != "DIRECT" for w in T["admin"].ok("get", "/api/warehouses")["items"])


def direct_setup(T, so_qty="100", direct_qty="100"):
    sup, cust, p = mk_supplier(T), mk_customer(T), mk_product(T)
    so = mk_so(T, cust["id"], [{"product_id": p["id"], "qty": so_qty, "unit_price": "15"}])
    po = T["purchaser"].ok("post", f"/api/sales-orders/{so['id']}/purchase-orders", {
        "supplier_id": sup["id"], "direct_ship": True,
        "lines": [{"sales_order_line_id": so["lines"][0]["id"], "qty": direct_qty, "unit_price": "10"}]}, idem=idem())
    po = T["manager"].ok("post", f"/api/purchase-orders/{po['id']}/approve")
    return sup, cust, p, so, po


def test_direct_shipment_posts_receipt_and_shipment_atomically(T):
    sup, cust, p, so, po = direct_setup(T)
    assert po["direct_ship"] and po["sales_order_doc_no"] == so["doc_no"]
    carrier = mk_supplier(T, name="供应商自有车队", code="WL9")
    r = T["warehouse"].ok("post", f"/api/purchase-orders/{po['id']}/direct-ship", {
        "carrier": "供应商车队", "lines": [{"order_line_id": po["lines"][0]["id"], "qty": "100", "settle_qty": "100",
                                           "sales_settle_qty": "99"}],
        "charges": [{"amount": "50", "supplier_id": carrier["id"]}]}, idem=idem())
    rc, sh = r["receipt"], r["shipment"]
    assert sh["direct_receipt_id"] == rc["id"] and rc["lines"][0]["batch_no"] == sh["lines"][0]["batch_no"]
    assert balance(T, "AP", sup["id"]) == D("1000.00") and balance(T, "AP", carrier["id"]) == D("50.00")
    assert balance(T, "AR", cust["id"]) == D("1485.00")
    row = stock_row(T, p["id"])
    assert D(row["qty"]) == 0 and D(row["amount"]) == 0
    mov = T["admin"].ok("get", "/api/inventory/movements", product_id=p["id"])["items"]
    assert {m["move_type"] for m in mov} == {"purchase_in", "sales_out"} and {m["warehouse_name"] for m in mov} == {"直发在途（虚拟仓）"}
    d = T["manager"].ok("get", f"/api/sales-orders/{so['id']}")
    assert d["status"] == "completed" and D(d["profit"]["cost"]) == D("1050.00")  # goods + inbound freight
    assert D(d["profit"]["spread"]) == D("435.00")
    assert T["admin"].ok("get", f"/api/purchase-orders/{po['id']}")["status"] == "completed"
    check_invariants(T["tenant_id"])


def test_direct_ship_rules_partial_idempotency_permissions(T, T2):
    sup, cust, p, so, po = direct_setup(T, so_qty="100", direct_qty="100")
    url = f"/api/purchase-orders/{po['id']}/direct-ship"
    line = po["lines"][0]["id"]
    assert T["purchaser"].post(url, {"lines": [{"order_line_id": line, "qty": "10"}]}).status_code == 403
    assert T2["manager"].post(url, {"lines": [{"order_line_id": line, "qty": "10"}]}).status_code == 404
    # partial delivery, retried with the same key -> one pair of documents
    key = idem()
    r1 = T["warehouse"].ok("post", url, {"lines": [{"order_line_id": line, "qty": "40"}]}, idem=key)
    r2 = T["warehouse"].ok("post", url, {"lines": [{"order_line_id": line, "qty": "40"}]}, idem=key)
    assert r1["receipt"]["id"] == r2["receipt"]["id"] and r1["shipment"]["id"] == r2["shipment"]["id"]
    assert balance(T, "AR", cust["id"]) == D("600.00")
    assert T["manager"].ok("get", f"/api/sales-orders/{so['id']}")["status"] == "partial"
    # over-delivery beyond the sales order tolerance rolls back BOTH sides
    r = T["warehouse"].post(url, {"lines": [{"order_line_id": line, "qty": "66"}]}, idem=idem())
    assert r.status_code == 400
    assert balance(T, "AP", sup["id"]) == D("400.00")
    # direct-ship qty on PO cannot exceed open sales qty
    assert T["purchaser"].post(f"/api/sales-orders/{so['id']}/purchase-orders", {"supplier_id": sup["id"], "direct_ship": True,
        "lines": [{"sales_order_line_id": so["lines"][0]["id"], "qty": "10", "unit_price": "10"}]}).status_code == 400
    # non-direct PO cannot use direct-ship
    normal = mk_po(T, sup["id"], [{"product_id": p["id"], "qty": "1", "unit_price": "1"}])
    assert T["warehouse"].post(f"/api/purchase-orders/{normal['id']}/direct-ship", {"lines": [
        {"order_line_id": normal["lines"][0]["id"], "qty": "1"}]}).status_code == 409
    # cancelled sales order blocks direct shipping
    check_invariants(T["tenant_id"])


def test_concurrent_direct_ship_same_key(T):
    sup, cust, p, so, po = direct_setup(T)
    key = idem()
    token = T["warehouse"].token

    def go(_):
        return Api(TestClient(app), token).post(f"/api/purchase-orders/{po['id']}/direct-ship",
                                                {"lines": [{"order_line_id": po["lines"][0]["id"], "qty": "30"}]}, idem=key)
    with ThreadPoolExecutor(4) as ex:
        res = list(ex.map(go, range(4)))
    assert all(r.status_code in (200, 201) for r in res), [r.text for r in res]
    assert len({r.json()["shipment"]["id"] for r in res}) == 1
    assert balance(T, "AR", cust["id"]) == D("450.00")
    check_invariants(T["tenant_id"])
