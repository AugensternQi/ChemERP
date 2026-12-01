"""Freight/handling charges: landed cost on receipts, outbound freight on shipments."""
from tests.conftest import idem
from tests.helpers import D, balance, check_invariants, mk_customer, mk_po, mk_product, mk_so, mk_supplier, stock_row


def test_receipt_freight_allocated_into_inventory_cost(T):
    sup = mk_supplier(T)
    carrier = mk_supplier(T, name="示例危运物流", code="WL01", terms=15)
    a, b = mk_product(T, "PA", "甲醇", "67-56-1"), mk_product(T, "PB", "乙醇", "64-17-5")
    po = mk_po(T, sup["id"], [{"product_id": a["id"], "qty": "1000", "unit_price": "3"},    # 3000
                              {"product_id": b["id"], "qty": "500", "unit_price": "2"}])    # 1000
    rc = T["warehouse"].ok("post", f"/api/purchase-orders/{po['id']}/receipts", {
        "warehouse_id": T["wh"], "lines": [{"order_line_id": l["id"], "qty": l["qty"]} for l in po["lines"]],
        "charges": [{"charge_type": "freight", "amount": "400.01", "supplier_id": carrier["id"], "allocate_by": "amount"},
                    {"charge_type": "handling", "amount": "150", "allocate_by": "qty"}]}, idem=idem())
    assert D(rc["charge_amount"]) == D("550.01")
    by_prod = {l["product_id"]: l for l in rc["lines"]}
    # freight by amount 3:1 -> 300.01 / 100.00 (remainder to last line: 400.01-300.01); handling by qty 2:1 -> 100 / 50
    assert D(by_prod[a["id"]]["charge_amount"]) + D(by_prod[b["id"]]["charge_amount"]) == D("550.01")
    assert D(by_prod[b["id"]]["charge_amount"]) == D("150.00")
    assert D(stock_row(T, a["id"])["amount"]) == D("3400.01")
    assert D(stock_row(T, b["id"])["amount"]) == D("1150.00")
    # payables: goods + handling to supplier, freight to carrier
    assert balance(T, "AP", sup["id"]) == D("4150.00")
    assert balance(T, "AP", carrier["id"]) == D("400.01")
    items = T["finance"].ok("get", "/api/finance/open-items", kind="AP", party_id=carrier["id"])["items"]
    assert items[0]["source_label"] == "入库费用" and items[0]["doc_no"] == rc["doc_no"]
    detail = T["admin"].ok("get", f"/api/purchase-orders/{po['id']}")
    assert {c["type_label"] for c in detail["receipts"][0]["charges"]} == {"运费", "装卸费"}
    # landed cost flows into sales cost
    cust = mk_customer(T)
    so = mk_so(T, cust["id"], [{"product_id": b["id"], "qty": "500", "unit_price": "3"}])
    T["warehouse"].ok("post", f"/api/sales-orders/{so['id']}/shipments", {"warehouse_id": T["wh"], "lines": [
        {"order_line_id": so["lines"][0]["id"], "qty": "500"}]}, idem=idem())
    p = T["manager"].ok("get", f"/api/sales-orders/{so['id']}")["profit"]
    assert D(p["cost"]) == D("1150.00") and D(p["spread"]) == D("350.00")
    check_invariants(T["tenant_id"])


def test_shipment_freight_reduces_profit_and_creates_payable(T):
    sup, cust, p = mk_supplier(T), mk_customer(T), mk_product(T)
    carrier = mk_supplier(T, name="示例物流", code="WL02")
    po = mk_po(T, sup["id"], [{"product_id": p["id"], "qty": "100", "unit_price": "10"}])
    T["warehouse"].ok("post", f"/api/purchase-orders/{po['id']}/receipts", {"warehouse_id": T["wh"], "lines": [
        {"order_line_id": po["lines"][0]["id"], "qty": "100"}]}, idem=idem())
    so = mk_so(T, cust["id"], [{"product_id": p["id"], "qty": "100", "unit_price": "15"}])
    # outbound freight needs a payee
    r = T["warehouse"].post(f"/api/sales-orders/{so['id']}/shipments", {"warehouse_id": T["wh"], "lines": [
        {"order_line_id": so["lines"][0]["id"], "qty": "100"}], "charges": [{"amount": "80"}]}, idem=idem())
    assert r.status_code == 400 and "承运商" in r.json()["detail"]
    sh = T["warehouse"].ok("post", f"/api/sales-orders/{so['id']}/shipments", {"warehouse_id": T["wh"], "lines": [
        {"order_line_id": so["lines"][0]["id"], "qty": "100"}], "charges": [{"amount": "80", "supplier_id": carrier["id"]}]},
        idem=idem())
    assert "charge_amount" not in sh  # hidden from warehouse role (cost)
    prof = T["manager"].ok("get", f"/api/sales-orders/{so['id']}")["profit"]
    assert D(prof["revenue"]) == D("1500.00") and D(prof["cost"]) == D("1000.00") and D(prof["freight"]) == D("80.00")
    # tax-inclusive spread 500; ex-VAT: 1327.43 - 884.96 = 442.48 (13%); freight 80 / 1.09 = 73.39 -> contribution 369.08
    assert D(prof["spread"]) == D("500.00") and D(prof["gross_profit"]) == D("442.48")
    assert D(prof["contribution"]) == D("369.08") and D(prof["margin"]) == D("0.3333")
    assert balance(T, "AP", carrier["id"]) == D("80.00")
    assert balance(T, "AR", cust["id"]) == D("1500.00")
    kpi = T["manager"].ok("get", "/api/dashboard")["kpi"]
    assert D(kpi["gross_profit_30d"]) == D("442.48") and D(kpi["contribution_30d"]) == D("369.08")
    assert D(stock_row(T, p["id"])["qty"]) == 0
    # cross-tenant payee rejected
    check_invariants(T["tenant_id"])


def test_charge_validation_and_isolation(T, T2):
    sup, p = mk_supplier(T), mk_product(T)
    other = mk_supplier(T2, name="外租户物流", code="X1")
    po = mk_po(T, sup["id"], [{"product_id": p["id"], "qty": "10", "unit_price": "0"}])  # zero-priced (sample)
    body = {"warehouse_id": T["wh"], "lines": [{"order_line_id": po["lines"][0]["id"], "qty": "10"}]}
    assert T["warehouse"].post(f"/api/purchase-orders/{po['id']}/receipts", body | {"charges": [
        {"amount": "5", "supplier_id": other["id"]}]}, idem=idem()).status_code == 404
    assert T["warehouse"].post(f"/api/purchase-orders/{po['id']}/receipts", body | {"charges": [
        {"amount": "-5"}]}, idem=idem()).status_code == 422
    # zero-value goods: allocation falls back to quantity, all freight lands in inventory
    T["warehouse"].ok("post", f"/api/purchase-orders/{po['id']}/receipts", body | {"charges": [{"amount": "12.34"}]}, idem=idem())
    assert D(stock_row(T, p["id"])["amount"]) == D("12.34")
    assert balance(T, "AP", sup["id"]) == D("12.34")
    check_invariants(T["tenant_id"])
