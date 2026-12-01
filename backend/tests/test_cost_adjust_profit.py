"""Late freight (费用补录), customer-billed freight, profit separation, tolerances, purchaser data access,
and direct-shipment virtual warehouse isolation."""
from concurrent.futures import ThreadPoolExecutor

from fastapi.testclient import TestClient

from app.main import app
from tests.conftest import Api, idem
from tests.helpers import (D, balance, check_invariants, mk_customer, mk_po, mk_product, mk_so, mk_supplier, receive,
                           ship, stock_row)
from tests.test_procurement import direct_setup


def _set(T, **kw):
    cur = T["admin"].ok("get", "/api/settings")
    body = {"company_name": cur["company_name"], "over_delivery_tolerance": cur["over_delivery_tolerance"],
            "low_margin_threshold": cur["low_margin_threshold"], **kw}
    return T["admin"].ok("put", "/api/settings", body)


def test_late_receipt_freight_splits_between_stock_and_cogs(T):
    sup, cust, p = mk_supplier(T), mk_customer(T), mk_product(T)
    carrier = mk_supplier(T, name="示例物流", code="WL1")
    po = mk_po(T, sup["id"], [{"product_id": p["id"], "qty": "100", "unit_price": "10"}])
    rc = receive(T, po, [100], batch="L1")
    so = mk_so(T, cust["id"], [{"product_id": p["id"], "qty": "40", "unit_price": "15"}])
    ship(T, so, [40])
    # freight invoice arrives after 40 of 100 were sold: 60% revalues stock, 40% is recognised as COGS at once
    adj = T["purchaser"].ok("post", "/api/cost-adjustments", {
        "doc_type": "purchase_receipt", "doc_id": rc["id"], "remark": "运费发票后到",
        "charges": [{"charge_type": "freight", "amount": "200", "supplier_id": carrier["id"]}]}, idem=idem())
    assert adj["doc_no"].startswith("FY") and D(adj["total_amount"]) == D("200.00")
    assert D(adj["inventory_amount"]) == D("120.00") and D(adj["cogs_amount"]) == D("80.00")
    assert adj["sales_order_id"] is None  # not traceable to one order -> period cost
    row = stock_row(T, p["id"])
    assert D(row["qty"]) == 60 and D(row["amount"]) == D("720.00")  # 600 goods + 120 freight
    assert balance(T, "AP", carrier["id"]) == D("200.00") and balance(T, "AP", sup["id"]) == D("1000.00")
    mov = T["admin"].ok("get", "/api/inventory/movements", product_id=p["id"], move_type="cost_adjust")["items"]
    assert len(mov) == 1 and D(mov[0]["qty"]) == 0 and D(mov[0]["amount"]) == D("120.00")
    # the remaining stock now carries the freight into the next sale
    so2 = mk_so(T, cust["id"], [{"product_id": p["id"], "qty": "60", "unit_price": "15"}])
    sh2 = ship(T, so2, [60])
    assert D(sh2["cost_amount"]) == D("720.00")
    # period profit includes the late COGS
    tot = T["manager"].ok("get", "/api/reports/profit-summary")
    assert D(tot["late_cost"]) == D("80.00") and D(tot["spread"]) == D("1500.00") - D("1000.00") - D("200.00")
    # visible on the purchase order; idempotent
    po_d = T["admin"].ok("get", f"/api/purchase-orders/{po['id']}")
    assert len(po_d["receipts"][0]["adjustments"]) == 1
    assert T["warehouse"].post("/api/cost-adjustments", {"doc_type": "purchase_receipt", "doc_id": rc["id"],
                                                          "charges": [{"amount": "1", "supplier_id": carrier["id"]}]}).status_code == 403
    assert T["purchaser"].post("/api/cost-adjustments", {"doc_type": "purchase_receipt", "doc_id": rc["id"],
                                                          "charges": []}).status_code == 400
    check_invariants(T["tenant_id"])


def test_late_freight_on_direct_shipment_is_attributed_to_the_sales_order(T):
    sup, cust, p, so, po = direct_setup(T)
    T["warehouse"].ok("post", f"/api/purchase-orders/{po['id']}/direct-ship",
                      {"lines": [{"order_line_id": po["lines"][0]["id"], "qty": "100"}]}, idem=idem())
    rc = T["admin"].ok("get", f"/api/purchase-orders/{po['id']}")["receipts"][0]
    adj = T["finance"].ok("post", "/api/cost-adjustments", {"doc_type": "purchase_receipt", "doc_id": rc["id"],
                                                             "charges": [{"amount": "30"}]}, idem=idem())
    assert D(adj["cogs_amount"]) == D("30.00") and adj["sales_order_id"] == so["id"]  # nothing in the virtual warehouse
    assert balance(T, "AP", sup["id"]) == D("1030.00")  # default payee = goods supplier
    prof = T["manager"].ok("get", f"/api/sales-orders/{so['id']}")["profit"]
    assert D(prof["late_cost"]) == D("30.00") and D(prof["spread"]) == D("1500.00") - D("1000.00") - D("30.00")
    row = stock_row(T, p["id"])
    assert D(row["qty"]) == 0 and D(row["amount"]) == 0
    check_invariants(T["tenant_id"])


def test_customer_freight_income_and_profit_measures(T):
    sup, cust, p = mk_supplier(T), mk_customer(T), mk_product(T)
    carrier = mk_supplier(T, name="示例物流", code="WL1")
    receive(T, mk_po(T, sup["id"], [{"product_id": p["id"], "qty": "100", "unit_price": "10"}]), [100])
    so = mk_so(T, cust["id"], [{"product_id": p["id"], "qty": "100", "unit_price": "15"}])
    sh = T["warehouse"].ok("post", f"/api/sales-orders/{so['id']}/shipments", {
        "warehouse_id": T["wh"], "lines": [{"order_line_id": so["lines"][0]["id"], "qty": "100"}],
        "charges": [{"amount": "100", "supplier_id": carrier["id"]}],
        "customer_charges": [{"amount": "109", "remark": "送货上门"}]}, idem=idem())
    assert "customer_charge_amount" not in sh and "total_amount" not in sh  # warehouse sees no prices
    assert balance(T, "AR", cust["id"]) == D("1609.00")
    # late: extra handling we pay + extra freight billed to the customer
    T["finance"].ok("post", "/api/cost-adjustments", {
        "doc_type": "sales_shipment", "doc_id": sh["id"], "charges": [{"charge_type": "handling", "amount": "9",
                                                                      "supplier_id": carrier["id"]}],
        "customer_charges": [{"amount": "10.9"}]}, idem=idem())
    assert balance(T, "AR", cust["id"]) == D("1619.90") and balance(T, "AP", carrier["id"]) == D("109.00")
    d = T["manager"].ok("get", f"/api/sales-orders/{so['id']}")
    prof = d["profit"]
    assert D(prof["revenue"]) == D("1500.00") and D(prof["freight_income"]) == D("119.90")
    assert D(prof["freight"]) == D("109.00") and D(prof["spread"]) == D("500.00")
    assert D(prof["gross_profit"]) == D("442.48")  # (1500 - 1000) / 1.13
    assert D(prof["contribution"]) == D("452.48")  # + (119.90 - 109) / 1.09 = 10.00
    assert D(prof["billed_amount"]) == D("1619.90") and D(prof["outstanding_amount"]) == D("1619.90")
    assert any(c["bill_to"] == "customer" for c in d["shipments"][0]["charges"])
    assert len(d["shipments"][0]["adjustments"]) == 1
    # cash collection is separate from profit
    T["finance"].ok("post", "/api/finance/receipts", {"party_id": cust["id"], "account_id": T["acct"], "amount": "1000"},
                    idem=idem())
    prof = T["manager"].ok("get", f"/api/sales-orders/{so['id']}")["profit"]
    assert D(prof["received_amount"]) == D("1000.00") and D(prof["collection_rate"]) == D("0.6173")
    # purchaser cannot bill customers
    assert T["purchaser"].post("/api/cost-adjustments", {"doc_type": "sales_shipment", "doc_id": sh["id"],
                                                          "customer_charges": [{"amount": "1"}]}).status_code == 403
    check_invariants(T["tenant_id"])


def test_configurable_tolerances(T):
    sup, cust, p = mk_supplier(T), mk_customer(T), mk_product(T)
    _set(T, receipt_over_tolerance="0", shipment_over_tolerance="0.1", settle_over_tolerance="0.01",
         settle_under_tolerance="0.02")
    s = T["sales"].ok("get", "/api/settings")
    assert D(s["receipt_over_tolerance"]) == 0 and D(s["shipment_over_tolerance"]) == D("0.1")
    po = mk_po(T, sup["id"], [{"product_id": p["id"], "qty": "100", "unit_price": "10"}])
    url = f"/api/purchase-orders/{po['id']}/receipts"
    line = po["lines"][0]["id"]
    assert T["warehouse"].post(url, {"warehouse_id": T["wh"], "lines": [{"order_line_id": line, "qty": "100.5"}]}).status_code == 400
    # settlement 2% under physical allowed, 3% not; 1% over allowed, 2% not
    assert T["warehouse"].post(url, {"warehouse_id": T["wh"], "lines": [
        {"order_line_id": line, "qty": "50", "settle_qty": "48.4"}]}).status_code == 400
    assert T["warehouse"].post(url, {"warehouse_id": T["wh"], "lines": [
        {"order_line_id": line, "qty": "50", "settle_qty": "51"}]}).status_code == 400
    T["warehouse"].ok("post", url, {"warehouse_id": T["wh"], "lines": [{"order_line_id": line, "qty": "50", "settle_qty": "49"}]},
                      idem=idem())
    T["warehouse"].ok("post", url, {"warehouse_id": T["wh"], "lines": [{"order_line_id": line, "qty": "50", "settle_qty": "50.5"}]},
                      idem=idem())
    so = mk_so(T, cust["id"], [{"product_id": p["id"], "qty": "90", "unit_price": "15"}])
    surl = f"/api/sales-orders/{so['id']}/shipments"
    assert T["warehouse"].post(surl, {"warehouse_id": T["wh"], "lines": [
        {"order_line_id": so["lines"][0]["id"], "qty": "99.1"}]}).status_code == 400
    T["warehouse"].ok("post", surl, {"warehouse_id": T["wh"], "lines": [{"order_line_id": so["lines"][0]["id"], "qty": "99"}]},
                      idem=idem())
    assert T["admin"].put("/api/settings", {"company_name": "x", "over_delivery_tolerance": "0.05",
                                            "low_margin_threshold": "0.05", "settle_under_tolerance": "1.5"}).status_code == 400
    assert T["manager"].put("/api/settings", {"company_name": "x", "over_delivery_tolerance": "0.05",
                                              "low_margin_threshold": "0.05"}).status_code == 403
    check_invariants(T["tenant_id"])


def test_purchaser_and_warehouse_cannot_see_selling_prices_or_profit(T):
    sup, cust, p = mk_supplier(T), mk_customer(T), mk_product(T)
    receive(T, mk_po(T, sup["id"], [{"product_id": p["id"], "qty": "10", "unit_price": "10"}]), [10])
    so = mk_so(T, cust["id"], [{"product_id": p["id"], "qty": "30", "unit_price": "15"}])
    for path in ("/api/sales-orders", f"/api/sales-orders/{so['id']}", "/api/sales-shipments"):
        assert T["purchaser"].get(path).status_code == 403
    dem = T["purchaser"].ok("get", "/api/procurement/demand")["items"]
    assert len(dem) == 1 and D(dem[0]["uncovered_qty"]) == 30 and dem[0]["customer_name"] == cust["name"]
    assert not any(k in dem[0] for k in ("unit_price", "amount", "entry_price", "total_amount"))
    sug = T["purchaser"].ok("get", f"/api/sales-orders/{so['id']}/procurement")
    assert "total_amount" not in sug["order"]
    hist = T["purchaser"].ok("get", "/api/price-history", product_id=p["id"])
    assert "sales" not in hist and "purchase" in hist
    dash = T["purchaser"].ok("get", "/api/dashboard")
    assert not any(k in dash["kpi"] for k in ("sales_30d", "gross_profit_30d", "receivable")) and dash["top_customers"] == []
    assert all("revenue" not in pt and "profit" not in pt for pt in dash["trend"])
    # warehouse: sees the order to ship it, but no prices and no profit
    d = T["warehouse"].ok("get", f"/api/sales-orders/{so['id']}")
    assert "total_amount" not in d and "unit_price" not in d["lines"][0] and "entry_price" not in d["lines"][0]
    assert d["profit"] == {}
    # sales sees prices but not profit; finance sees both
    d = T["sales"].ok("get", f"/api/sales-orders/{so['id']}")
    assert "total_amount" in d and "gross_profit" not in d["profit"] and "spread" not in d["profit"]
    assert "gross_profit" in T["finance"].ok("get", f"/api/sales-orders/{so['id']}")["profit"]
    s = T["purchaser"].ok("get", "/api/search", q=so["doc_no"])["items"]
    assert not any(i["type"] == "sales_order" for i in s)


def test_virtual_warehouse_isolation_and_concurrent_direct_ships(T):
    sup, cust, p, so, po = direct_setup(T)
    line = po["lines"][0]["id"]
    vw = None
    # first direct ship creates the virtual warehouse
    T["warehouse"].ok("post", f"/api/purchase-orders/{po['id']}/direct-ship",
                      {"lines": [{"order_line_id": line, "qty": "10"}]}, idem=idem())
    for w in T["admin"].ok("get", "/api/warehouses", include_virtual=True)["items"]:
        if w["code"] == "DIRECT":
            vw = w["id"]
    assert vw
    # the virtual warehouse cannot be used by normal postings
    normal = mk_po(T, sup["id"], [{"product_id": p["id"], "qty": "5", "unit_price": "10"}])
    assert T["warehouse"].post(f"/api/purchase-orders/{normal['id']}/receipts", {"warehouse_id": vw, "lines": [
        {"order_line_id": normal["lines"][0]["id"], "qty": "5"}]}).status_code == 409
    assert T["warehouse"].post(f"/api/sales-orders/{so['id']}/shipments", {"warehouse_id": vw, "lines": [
        {"order_line_id": so["lines"][0]["id"], "qty": "1"}]}).status_code == 409
    assert T["warehouse"].post("/api/inventory/adjustments", {"warehouse_id": vw, "reason": "other", "lines": [
        {"product_id": p["id"], "qty": "1", "unit_cost": "1"}]}).status_code == 409
    # physical reports exclude it
    receive(T, normal, [5])
    assert D(stock_row(T, p["id"])["qty"]) == 5
    assert all(b["warehouse_id"] != vw for b in T["admin"].ok("get", "/api/inventory/balances", include_zero=True)["items"])
    # concurrent direct ships of 50 each against 90 remaining (+5% tolerance = 95): exactly one succeeds
    token = T["warehouse"].token

    def go(_):
        return Api(TestClient(app), token).post(f"/api/purchase-orders/{po['id']}/direct-ship",
                                                 {"lines": [{"order_line_id": line, "qty": "50"}]}, idem=idem())
    with ThreadPoolExecutor(2) as ex:
        res = list(ex.map(go, range(2)))
    assert sorted(r.status_code for r in res) == [201, 400], [r.text for r in res]
    d = T["manager"].ok("get", f"/api/sales-orders/{so['id']}")
    assert D(d["lines"][0]["shipped_qty"]) == 60 and D(d["profit"]["cost"]) == D("600.00")  # batch cost = purchase value
    check_invariants(T["tenant_id"])
