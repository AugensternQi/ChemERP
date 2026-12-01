"""Transfers, stock counts, hard reservations, sales-linked allocation, batch holds / expiry and traceability."""
from concurrent.futures import ThreadPoolExecutor
from datetime import date, timedelta

from fastapi.testclient import TestClient

from app.main import app
from app.numbers import biz_today
from tests.conftest import Api, idem
from tests.helpers import D, check_invariants, mk_customer, mk_po, mk_product, mk_so, mk_supplier, receive, ship, stock_row


def _recv(T, sup, p, qty, batch, price="10", **dates):
    po = mk_po(T, sup["id"], [{"product_id": p["id"], "qty": str(qty), "unit_price": price}])
    line = {"order_line_id": po["lines"][0]["id"], "qty": str(qty), "batch_no": batch, **dates}
    return T["warehouse"].ok("post", f"/api/purchase-orders/{po['id']}/receipts", {"warehouse_id": T["wh"], "lines": [line]},
                             idem=idem())


def _batch(T, p, batch_no):
    return next(b for b in T["admin"].ok("get", "/api/inventory/batches", product_id=p["id"], in_stock=False)["items"]
                if b["batch_no"] == batch_no)


def test_transfer_moves_batch_at_cost(T):
    sup, p = mk_supplier(T), mk_product(T)
    _recv(T, sup, p, 100, "T1")
    t = T["warehouse"].ok("post", "/api/inventory/transfers", {"from_warehouse_id": T["wh"], "to_warehouse_id": T["wh2"],
                                                               "lines": [{"product_id": p["id"], "batch_no": "T1", "qty": "40"}]}, idem=idem())
    assert t["doc_no"].startswith("DB") and "amount" not in t["lines"][0]  # warehouse role: no cost
    bals = {b["warehouse_id"]: b for b in T["admin"].ok("get", "/api/inventory/balances", product_id=p["id"])["items"]}
    assert D(bals[T["wh"]]["qty"]) == 60 and D(bals[T["wh2"]]["qty"]) == 40 and D(bals[T["wh2"]]["amount"]) == D("400.00")
    assert D(stock_row(T, p["id"])["amount"]) == D("1000.00")
    bad = {"from_warehouse_id": T["wh"], "to_warehouse_id": T["wh"], "lines": [{"product_id": p["id"], "qty": "1"}]}
    assert T["warehouse"].post("/api/inventory/transfers", bad).status_code == 400
    bad["to_warehouse_id"] = T["wh2"]
    bad["lines"][0]["qty"] = "61"
    assert T["warehouse"].post("/api/inventory/transfers", bad).status_code == 409
    assert T["sales"].post("/api/inventory/transfers", bad).status_code == 403
    check_invariants(T["tenant_id"])


def test_stock_count_posts_differences(T):
    sup, p, p2 = mk_supplier(T), mk_product(T), mk_product(T, code="P2", name="乙醇", cas="64-17-5")
    _recv(T, sup, p, 100, "C1")
    _recv(T, sup, p2, 50, "", price="8")
    c = T["warehouse"].ok("post", "/api/inventory/counts", {"warehouse_id": T["wh"]}, idem=idem())
    assert c["status"] == "draft" and c["line_count"] == 2
    # stock moves while counting: 10 more of p arrive; difference is computed against book at posting time
    _recv(T, sup, p, 10, "C1")
    c = T["warehouse"].ok("put", f"/api/inventory/counts/{c['id']}", {"lines": [
        {"product_id": p["id"], "batch_no": "C1", "counted_qty": "108"},
        {"product_id": p2["id"], "batch_no": "", "counted_qty": "52"},
        {"product_id": p2["id"], "batch_no": "FOUND", "counted_qty": "3"}]})
    assert c["counted_count"] == 3
    c = T["manager"].ok("post", f"/api/inventory/counts/{c['id']}/post")
    assert c["status"] == "posted"
    lines = {(l["product_id"], l["batch_no"]): l for l in c["lines"]}
    assert D(lines[(p["id"], "C1")]["diff_qty"]) == -2 and D(lines[(p2["id"], "")]["diff_qty"]) == 2
    assert D(lines[(p2["id"], "")]["amount"]) == D("16.00")  # gain at batch cost 8
    assert D(c["loss_amount"]) == D("20.00") and D(c["gain_amount"]) == D("40.00")  # 16 + found 3 @ avg 8
    assert D(stock_row(T, p["id"])["qty"]) == 108 and D(stock_row(T, p2["id"])["qty"]) == 55
    assert T["manager"].post(f"/api/inventory/counts/{c['id']}/post").status_code == 409
    assert T["warehouse"].put(f"/api/inventory/counts/{c['id']}", {"lines": []}).status_code == 409
    check_invariants(T["tenant_id"])


def test_reservations_protect_stock_and_are_consumed(T):
    sup, cust, p = mk_supplier(T), mk_customer(T), mk_product(T)
    _recv(T, sup, p, 100, "R1")
    so_a = mk_so(T, cust["id"], [{"product_id": p["id"], "qty": "70", "unit_price": "15"}])
    so_b = mk_so(T, cust["id"], [{"product_id": p["id"], "qty": "50", "unit_price": "15"}])
    r = T["sales"].ok("post", "/api/inventory/reservations", {"sales_order_line_id": so_a["lines"][0]["id"],
                                                              "warehouse_id": T["wh"], "qty": "70"})
    assert D(r["open_qty"]) == 70
    assert T["sales"].post("/api/inventory/reservations", {"sales_order_line_id": so_b["lines"][0]["id"],
                                                           "warehouse_id": T["wh"], "qty": "31"}).status_code == 409
    assert D(stock_row(T, p["id"])["locked"]) == 70
    # order B can only take the unlocked 30
    url = f"/api/sales-orders/{so_b['id']}/shipments"
    r = T["warehouse"].post(url, {"warehouse_id": T["wh"], "lines": [{"order_line_id": so_b["lines"][0]["id"], "qty": "31"}]})
    assert r.status_code == 409 and "锁定" in r.json()["detail"]
    ship(T, so_b, [30])
    # transfers cannot take locked stock either
    assert T["warehouse"].post("/api/inventory/transfers", {"from_warehouse_id": T["wh"], "to_warehouse_id": T["wh2"],
                                                            "lines": [{"product_id": p["id"], "qty": "1"}]}).status_code == 409
    # order A ships and consumes its reservation
    ship(T, so_a, [70])
    res = T["admin"].ok("get", "/api/inventory/reservations", sales_order_id=so_a["id"], active=False)["items"]
    assert len(res) == 1 and D(res[0]["consumed_qty"]) == 70 and not res[0]["active"]
    # other salesperson cannot reserve on someone else's order
    so_c = mk_so(T, cust["id"], [{"product_id": p["id"], "qty": "5", "unit_price": "15"}])
    assert T["sales2"].post("/api/inventory/reservations", {"sales_order_line_id": so_c["lines"][0]["id"],
                                                            "warehouse_id": T["wh"], "qty": "1"}).status_code == 404
    check_invariants(T["tenant_id"])


def test_release_on_cancel_and_manual_release(T):
    sup, cust, p = mk_supplier(T), mk_customer(T), mk_product(T)
    _recv(T, sup, p, 100, "R2")
    so = mk_so(T, cust["id"], [{"product_id": p["id"], "qty": "40", "unit_price": "15"}])
    r = T["warehouse"].ok("post", "/api/inventory/reservations", {"sales_order_line_id": so["lines"][0]["id"],
                                                                  "warehouse_id": T["wh"], "batch_no": "R2", "qty": "40"})
    rel = T["warehouse"].ok("post", f"/api/inventory/reservations/{r['id']}/release", {"reason": "客户延期"})
    assert not rel["active"]
    T["warehouse"].ok("post", "/api/inventory/reservations", {"sales_order_line_id": so["lines"][0]["id"],
                                                              "warehouse_id": T["wh"], "qty": "40"})
    T["manager"].ok("post", f"/api/sales-orders/{so['id']}/cancel")
    assert T["admin"].ok("get", "/api/inventory/reservations", sales_order_id=so["id"])["items"] == []
    assert D(stock_row(T, p["id"])["locked"]) == 0


def test_sales_linked_purchase_is_allocated_to_its_order(T):
    sup, cust, p = mk_supplier(T), mk_customer(T), mk_product(T)
    so = mk_so(T, cust["id"], [{"product_id": p["id"], "qty": "60", "unit_price": "15"}])
    other = mk_so(T, cust["id"], [{"product_id": p["id"], "qty": "60", "unit_price": "16"}])
    po = T["purchaser"].ok("post", f"/api/sales-orders/{so['id']}/purchase-orders", {"supplier_id": sup["id"], "lines": [
        {"sales_order_line_id": so["lines"][0]["id"], "qty": "60", "unit_price": "10"}]}, idem=idem())
    po = T["manager"].ok("post", f"/api/purchase-orders/{po['id']}/approve")
    T["warehouse"].ok("post", f"/api/purchase-orders/{po['id']}/receipts", {"warehouse_id": T["wh"], "lines": [
        {"order_line_id": po["lines"][0]["id"], "qty": "60", "batch_no": "LINK1"}]}, idem=idem())
    res = T["admin"].ok("get", "/api/inventory/reservations", sales_order_id=so["id"])["items"]
    assert len(res) == 1 and res[0]["source"] == "po_receipt" and res[0]["batch_no"] == "LINK1" and D(res[0]["qty"]) == 60
    # the other order cannot take goods bought for this one
    r = T["warehouse"].post(f"/api/sales-orders/{other['id']}/shipments", {"warehouse_id": T["wh"], "lines": [
        {"order_line_id": other["lines"][0]["id"], "qty": "1"}]})
    assert r.status_code == 409
    sh = ship(T, so, [60])
    assert sh["lines"][0]["batch_no"] == "LINK1"
    check_invariants(T["tenant_id"])


def test_batch_hold_and_expiry_block_sales_and_fefo(T):
    sup, cust, p = mk_supplier(T), mk_customer(T), mk_product(T)
    today = biz_today()
    _recv(T, sup, p, 10, "OLD", expiry_date=str(today - timedelta(days=1)))
    _recv(T, sup, p, 10, "LATE", expiry_date=str(today + timedelta(days=300)))
    _recv(T, sup, p, 10, "SOON", mfg_date=str(today - timedelta(days=10)), expiry_date=str(today + timedelta(days=20)))
    b = _batch(T, p, "SOON")
    assert b["supplier_name"] == sup["name"] and b["days_to_expiry"] == 20
    alerts = T["admin"].ok("get", "/api/inventory/alerts")
    assert {x["batch_no"] for x in alerts["expiring"]} == {"OLD", "SOON"}
    so = mk_so(T, cust["id"], [{"product_id": p["id"], "qty": "12", "unit_price": "15"}])
    # FEFO skips the expired batch and takes SOON first
    sh = ship(T, so, [12])
    assert [(l["batch_no"], D(l["qty"])) for l in sh["lines"]] == [("SOON", 10), ("LATE", 2)]
    # expired batch cannot be shipped explicitly; held batch neither
    so2 = mk_so(T, cust["id"], [{"product_id": p["id"], "qty": "5", "unit_price": "15"}])
    url = f"/api/sales-orders/{so2['id']}/shipments"
    body = lambda bn: {"warehouse_id": T["wh"], "lines": [{"order_line_id": so2["lines"][0]["id"], "qty": "1", "batch_no": bn}]}  # noqa: E731
    assert T["warehouse"].post(url, body("OLD")).status_code == 409
    late = _batch(T, p, "LATE")
    assert T["warehouse"].post(f"/api/inventory/batches/{late['id']}/hold", {"hold": True}).status_code == 400
    assert T["finance"].post(f"/api/inventory/batches/{late['id']}/hold", {"hold": True, "reason": "x"}).status_code == 403
    T["warehouse"].ok("post", f"/api/inventory/batches/{late['id']}/hold", {"hold": True, "reason": "客户投诉，待复检"})
    r = T["warehouse"].post(url, body("LATE"))
    assert r.status_code == 409 and "冻结" in r.json()["detail"]
    r = T["warehouse"].post(url, {"warehouse_id": T["wh"], "lines": [{"order_line_id": so2["lines"][0]["id"], "qty": "1"}]})
    assert r.status_code == 409  # nothing sellable left (OLD expired, LATE held)
    assert D(stock_row(T, p["id"])["held"]) == 8
    # held stock can still go back to the supplier or be transferred
    T["warehouse"].ok("post", "/api/inventory/transfers", {"from_warehouse_id": T["wh"], "to_warehouse_id": T["wh2"],
                                                           "lines": [{"product_id": p["id"], "batch_no": "LATE", "qty": "8"}]},
                      idem=idem())
    assert T["sales"].post(f"/api/inventory/batches/{late['id']}/hold", {"hold": False}).status_code == 403
    T["warehouse"].ok("post", f"/api/inventory/batches/{late['id']}/hold", {"hold": False, "reason": "复检合格"})
    ship(T, so2, [5], wh=T["wh2"])
    check_invariants(T["tenant_id"])


def test_batch_trace_backward_and_forward(T, T2):
    sup, p = mk_supplier(T), mk_product(T)
    c1, c2 = mk_customer(T), mk_customer(T, name="示例客户二", code="C2")
    _recv(T, sup, p, 100, "TR9")
    ship(T, mk_so(T, c1["id"], [{"product_id": p["id"], "qty": "30", "unit_price": "15"}]), [30])
    ship(T, mk_so(T, c2["id"], [{"product_id": p["id"], "qty": "20", "unit_price": "15"}]), [20])
    tr = T["manager"].ok("get", "/api/inventory/trace", product_id=p["id"], batch_no="TR9")
    assert tr["batch"]["supplier_name"] == sup["name"]
    assert len(tr["inbound"]) == 1 and tr["inbound"][0]["supplier_name"] == sup["name"]
    assert tr["customers"] == sorted([c1["name"], c2["name"]]) and len(tr["outbound"]) == 2
    assert D(tr["balances"][0]["qty"]) == 50 and len(tr["movements"]) == 3
    # sales staff only see their visible orders' shipments, warehouse sees no prices
    w = T["warehouse"].ok("get", "/api/inventory/trace", product_id=p["id"], batch_no="TR9")
    assert "amount" not in w["outbound"][0] and "amount" not in w["inbound"][0]
    assert T2["manager"].get("/api/inventory/trace", product_id=p["id"], batch_no="TR9").status_code == 404


def test_concurrent_reservation_and_shipment_cannot_double_allocate(T):
    sup, cust, p = mk_supplier(T), mk_customer(T), mk_product(T)
    _recv(T, sup, p, 100, "CC")
    so_r = mk_so(T, cust["id"], [{"product_id": p["id"], "qty": "60", "unit_price": "15"}])
    so_s = mk_so(T, cust["id"], [{"product_id": p["id"], "qty": "60", "unit_price": "15"}])
    tok = T["warehouse"].token

    def go(i):
        api = Api(TestClient(app), tok)
        if i == 0:
            return api.post("/api/inventory/reservations", {"sales_order_line_id": so_r["lines"][0]["id"],
                                                            "warehouse_id": T["wh"], "qty": "60"})
        return api.post(f"/api/sales-orders/{so_s['id']}/shipments", {"warehouse_id": T["wh"], "lines": [
            {"order_line_id": so_s["lines"][0]["id"], "qty": "60"}]}, idem=idem())
    with ThreadPoolExecutor(2) as ex:
        res = list(ex.map(go, range(2)))
    codes = sorted(r.status_code for r in res)
    assert codes == [201, 409], [r.text for r in res]
    check_invariants(T["tenant_id"])
