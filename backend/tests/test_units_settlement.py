"""Multi-unit order entry and delivered-vs-settled quantities."""
from tests.conftest import idem
from tests.helpers import D, balance, check_invariants, mk_customer, mk_product, mk_supplier, stock_row


def setup(T):
    sup, cust = mk_supplier(T), mk_customer(T)
    p = T["admin"].ok("post", "/api/products", {"code": "PU1", "name": "乙二醇", "base_unit": "kg", "package_unit": "桶",
                                                "package_size": "230", "purchase_price": "4.3", "sale_price": "5.05"})
    T["admin"].ok("put", f"/api/products/{p['id']}/units", {"units": [{"unit": "吨", "factor": "1000"}, {"unit": "小桶", "factor": "30"}]})
    return sup, cust, p


def test_units_listing_and_validation(T):
    sup, cust, p = setup(T)
    units = {u["unit"]: D(u["factor"]) for u in T["admin"].ok("get", f"/api/products/{p['id']}/units")["items"]}
    assert units == {"kg": 1, "桶": 230, "小桶": 30, "吨": 1000}
    listed = T["sales"].ok("get", "/api/products", q="PU1")["items"][0]
    assert [u["unit"] for u in listed["units"]] == ["kg", "桶", "小桶", "吨"]
    assert T["admin"].put(f"/api/products/{p['id']}/units", {"units": [{"unit": "kg", "factor": "1"}]}).status_code == 400
    assert T["admin"].put(f"/api/products/{p['id']}/units", {"units": [{"unit": "x", "factor": "0"}]}).status_code == 400
    assert T["sales"].put(f"/api/products/{p['id']}/units", {"units": []}).status_code == 403
    # unknown unit on an order line
    r = T["sales"].post("/api/sales-orders", {"customer_id": cust["id"], "lines": [
        {"product_id": p["id"], "unit": "箱", "qty": "1", "unit_price": "1"}]})
    assert r.status_code == 400 and "箱" in r.json()["detail"]


def test_order_in_tons_and_packages_exact_amounts(T):
    sup, cust, p = setup(T)
    po = T["purchaser"].ok("post", "/api/purchase-orders", {"supplier_id": sup["id"], "lines": [
        {"product_id": p["id"], "unit": "吨", "qty": "20", "unit_price": "4250"},
        {"product_id": p["id"], "unit": "小桶", "qty": "1000", "unit_price": "100"}]})  # 100元/30kg -> 3.3333/kg
    l1, l2 = po["lines"]
    assert D(l1["qty"]) == 20000 and D(l1["unit_qty"]) == 20 and l1["unit"] == "吨" and D(l1["amount"]) == D("85000.00")
    assert D(l2["qty"]) == 30000 and D(l2["amount"]) == D("100000.00") and D(l2["unit_price"]) == D("3.3333")
    T["manager"].ok("post", f"/api/purchase-orders/{po['id']}/approve")
    # receive everything: values follow the entered price exactly, not the rounded base price
    T["warehouse"].ok("post", f"/api/purchase-orders/{po['id']}/receipts", {"warehouse_id": T["wh"], "lines": [
        {"order_line_id": l1["id"], "qty": "20000"}, {"order_line_id": l2["id"], "qty": "30000"}]}, idem=idem())
    assert balance(T, "AP", sup["id"]) == D("185000.00")
    assert D(stock_row(T, p["id"])["amount"]) == D("185000.00")
    # history shows entry unit and price
    h = T["admin"].ok("get", "/api/price-history", product_id=p["id"])["purchase"]
    assert {(x["unit"], D(x["unit_price"])) for x in h} == {("吨", D("4250")), ("小桶", D("100"))}
    check_invariants(T["tenant_id"])


def test_settlement_quantity_differs_from_delivery(T):
    sup, cust, p = setup(T)
    po = T["purchaser"].ok("post", "/api/purchase-orders", {"supplier_id": sup["id"], "lines": [
        {"product_id": p["id"], "unit": "吨", "qty": "20", "unit_price": "4300"}]})
    T["manager"].ok("post", f"/api/purchase-orders/{po['id']}/approve")
    # truck weighed 20.06 t at our gate, supplier invoices 20.00 t
    rc = T["warehouse"].ok("post", f"/api/purchase-orders/{po['id']}/receipts", {"warehouse_id": T["wh"], "lines": [
        {"order_line_id": po["lines"][0]["id"], "qty": "20060", "settle_qty": "20000"}]}, idem=idem())
    assert D(rc["lines"][0]["qty"]) == 20060 and D(rc["lines"][0]["settle_qty"]) == 20000
    assert balance(T, "AP", sup["id"]) == D("86000.00")
    row = stock_row(T, p["id"])
    assert D(row["qty"]) == 20060 and D(row["amount"]) == D("86000.00")  # weight gain lowers unit cost
    po = T["admin"].ok("get", f"/api/purchase-orders/{po['id']}")
    assert D(po["lines"][0]["received_qty"]) == 20060 and D(po["lines"][0]["settled_qty"]) == 20000

    so = T["sales"].ok("post", "/api/sales-orders", {"customer_id": cust["id"], "lines": [
        {"product_id": p["id"], "unit": "吨", "qty": "10", "unit_price": "5000"}]})
    T["manager"].ok("post", f"/api/sales-orders/{so['id']}/approve")
    # shipped 10.00 t, customer's weighbridge signs 9.95 t -> bill 9.95 t
    sh = T["warehouse"].ok("post", f"/api/sales-orders/{so['id']}/shipments", {"warehouse_id": T["wh"], "lines": [
        {"order_line_id": so["lines"][0]["id"], "qty": "10000", "settle_qty": "9950"}]}, idem=idem())
    sh = T["manager"].ok("get", f"/api/sales-shipments/{sh['id']}")
    assert D(sh["total_amount"]) == D("49750.00")
    assert balance(T, "AR", cust["id"]) == D("49750.00")
    assert D(stock_row(T, p["id"])["qty"]) == 10060
    d = T["manager"].ok("get", f"/api/sales-orders/{so['id']}")
    assert D(d["profit"]["revenue"]) == D("49750.00")
    assert D(d["profit"]["cost"]) == D("42871.39")  # 10000/20060 of 86000.00
    assert D(d["lines"][0]["shipped_qty"]) == 10000 and D(d["lines"][0]["settled_qty"]) == 9950
    # settlement may not exceed delivery beyond tolerance
    so2 = T["sales"].ok("post", "/api/sales-orders", {"customer_id": cust["id"], "lines": [
        {"product_id": p["id"], "qty": "100", "unit_price": "5"}]})
    T["manager"].ok("post", f"/api/sales-orders/{so2['id']}/approve")
    r = T["warehouse"].post(f"/api/sales-orders/{so2['id']}/shipments", {"warehouse_id": T["wh"], "lines": [
        {"order_line_id": so2["lines"][0]["id"], "qty": "100", "settle_qty": "106"}]}, idem=idem())
    assert r.status_code == 400 and "结算数量" in r.json()["detail"]
    check_invariants(T["tenant_id"])


def test_partial_return_values_follow_settled_amount(T):
    sup, cust, p = setup(T)
    T["warehouse"].ok("post", "/api/inventory/adjustments", {"warehouse_id": T["wh"], "reason": "opening", "lines": [
        {"product_id": p["id"], "batch_no": "A", "qty": "3000", "unit_cost": "4"}]})
    so = T["sales"].ok("post", "/api/sales-orders", {"customer_id": cust["id"], "lines": [
        {"product_id": p["id"], "unit": "小桶", "qty": "100", "unit_price": "150"}]})  # 3000 kg, ¥15000
    T["manager"].ok("post", f"/api/sales-orders/{so['id']}/approve")
    sh = T["warehouse"].ok("post", f"/api/sales-orders/{so['id']}/shipments", {"warehouse_id": T["wh"], "lines": [
        {"order_line_id": so["lines"][0]["id"], "qty": "3000", "settle_qty": "2970"}]}, idem=idem())  # 99 小桶 billed
    sh = T["manager"].ok("get", f"/api/sales-shipments/{sh['id']}")
    assert D(sh["total_amount"]) == D("14850.00")
    # return 10 of 100 drums physically (300 kg): credit = 10% of billed value
    rt = T["manager"].ok("post", f"/api/sales-shipments/{sh['id']}/returns", {"lines": [
        {"source_line_id": sh["lines"][0]["id"], "qty": "300"}]}, idem=idem())
    assert D(rt["total_amount"]) == D("1485.00") and D(rt["cost_amount"]) == D("1200.00")
    assert balance(T, "AR", cust["id"]) == D("13365.00")
    check_invariants(T["tenant_id"])


def test_fifo_split_keeps_settled_value_exact(T):
    sup, cust, p = setup(T)
    for b in ("B1", "B2"):
        T["warehouse"].ok("post", "/api/inventory/adjustments", {"warehouse_id": T["wh"], "reason": "opening", "lines": [
            {"product_id": p["id"], "batch_no": b, "qty": "333", "unit_cost": "4"}]}, idem=idem())
    so = T["sales"].ok("post", "/api/sales-orders", {"customer_id": cust["id"], "lines": [
        {"product_id": p["id"], "unit": "吨", "qty": "0.5", "unit_price": "6999.99"}]})
    T["manager"].ok("post", f"/api/sales-orders/{so['id']}/approve")
    sh = T["warehouse"].ok("post", f"/api/sales-orders/{so['id']}/shipments", {"warehouse_id": T["wh"], "lines": [
        {"order_line_id": so["lines"][0]["id"], "qty": "500", "settle_qty": "499"}]}, idem=idem())
    assert [l["batch_no"] for l in sh["lines"]] == ["B1", "B2"]
    assert sum(D(l["settle_qty"]) for l in sh["lines"]) == 499
    sh = T["manager"].ok("get", f"/api/sales-shipments/{sh['id']}")
    assert D(sh["total_amount"]) == D("3493.00")  # 0.499 t × 6999.99 = 3492.995 -> 3493.00, split across batches
    check_invariants(T["tenant_id"])
