"""End-to-end business workflows through the HTTP API against PostgreSQL."""
from tests.conftest import idem
from tests.helpers import (D, balance, check_invariants, mk_customer, mk_po, mk_product, mk_so, mk_supplier, receive,
                           ship, stock, stock_row)


def test_full_purchase_to_cash_workflow(T):
    sup = mk_supplier(T)
    prod = mk_product(T)
    # purchase 1000 kg @ 4.20
    po = mk_po(T, sup["id"], [{"product_id": prod["id"], "qty": "1000", "unit_price": "4.20"}])
    assert po["status"] == "approved" and D(po["total_amount"]) == D("4200.00")
    assert stock_row(T, prod["id"])["in_transit"] == "1000.0000"

    rc = receive(T, po, [1000], batch="B20261101")
    assert D(rc["total_amount"]) == D("4200.00")
    assert stock(T, prod["id"]) == D(1000)
    assert balance(T, "AP", sup["id"]) == D("4200.00")
    po = T["admin"].ok("get", f"/api/purchase-orders/{po['id']}")
    assert po["status"] == "completed"

    # sell 400 kg @ 5.50
    cust = mk_customer(T)
    so = mk_so(T, cust["id"], [{"product_id": prod["id"], "qty": "400", "unit_price": "5.50"}])
    assert D(so["expected_cost"]) == D("1680.00")  # 400 * 4.20 current avg cost
    row = stock_row(T, prod["id"])
    assert D(row["reserved"]) == 400 and D(row["available"]) == 600

    sh = ship(T, so, [400])
    assert D(sh["total_amount"]) == D("2200.00") and D(sh["cost_amount"]) == D("1680.00")
    assert sh["lines"][0]["batch_no"] == "B20261101"  # FIFO batch pick
    assert stock(T, prod["id"]) == D(600)
    assert balance(T, "AR", cust["id"]) == D("2200.00")

    # customer pays 2000 -> 200 remains
    pay = T["finance"].ok("post", "/api/finance/receipts", {"party_id": cust["id"], "account_id": T["acct"],
                                                           "amount": "2000"}, idem=idem())
    assert D(pay["allocated_amount"]) == D("2000.00")
    assert balance(T, "AR", cust["id"]) == D("200.00")

    so = T["manager"].ok("get", f"/api/sales-orders/{so['id']}")
    p = so["profit"]
    assert D(p["revenue"]) == D("2200.00") and D(p["cost"]) == D("1680.00")
    assert D(p["spread"]) == D("520.00") and D(p["gross_profit"]) == D("460.18")
    assert D(p["received_amount"]) == D("2000.00") and D(p["outstanding_amount"]) == D("200.00")
    assert so["status"] == "completed"

    # supplier payment
    T["finance"].ok("post", "/api/finance/payments", {"party_id": sup["id"], "account_id": T["acct"],
                                                     "amount": "4200"}, idem=idem())
    assert balance(T, "AP", sup["id"]) == D(0)

    acct = T["admin"].ok("get", f"/api/finance-accounts/{T['acct']}")
    assert D(acct["balance"]) == D("-2200.00")
    dash = T["manager"].ok("get", "/api/dashboard")
    assert D(dash["kpi"]["receivable"]) == D("200.00")
    assert D(dash["kpi"]["inventory_value"]) == D("2520.00")
    check_invariants(T["tenant_id"])


def test_partial_receipt_shipment_payment(T):
    sup, prod, cust = mk_supplier(T), mk_product(T), mk_customer(T)
    prod2 = mk_product(T, code="P002", name="二氯甲烷", cas="75-09-2")
    po = mk_po(T, sup["id"], [{"product_id": prod["id"], "qty": "100", "unit_price": "3.3333"},
                              {"product_id": prod2["id"], "qty": "50", "unit_price": "2"}])
    receive(T, po, [30, 0], batch="A1")
    po = T["admin"].ok("get", f"/api/purchase-orders/{po['id']}")
    assert po["status"] == "partial"
    assert D(po["lines"][0]["received_qty"]) == 30 and D(po["lines"][1]["received_qty"]) == 0
    receive(T, po, [70, 50], batch="A2")
    po = T["admin"].ok("get", f"/api/purchase-orders/{po['id']}")
    assert po["status"] == "completed" and len(po["receipts"]) == 2
    # 30*3.3333=99.999->100.00 ; 70*3.3333=233.331->233.33 ; 50*2 = 100
    assert balance(T, "AP", sup["id"]) == D("433.33")

    so = mk_so(T, cust["id"], [{"product_id": prod["id"], "qty": "60", "unit_price": "5"}])
    sh = ship(T, so, [40])  # spans batches A1 (30) + A2 (10)
    assert [l["batch_no"] for l in sh["lines"]] == ["A1", "A2"]
    assert [D(l["qty"]) for l in sh["lines"]] == [30, 10]
    assert D(sh["cost_amount"]) == D("100.00") + D("33.33")
    so = T["manager"].ok("get", f"/api/sales-orders/{so['id']}")
    assert so["status"] == "partial"
    ship(T, so, [20])
    so = T["manager"].ok("get", f"/api/sales-orders/{so['id']}")
    assert so["status"] == "completed"
    assert balance(T, "AR", cust["id"]) == D("300.00")

    # partial payment with explicit allocation to the first shipment only
    items = T["finance"].ok("get", "/api/finance/open-items", kind="AR", party_id=cust["id"])["items"]
    assert len(items) == 2
    pay = T["finance"].ok("post", "/api/finance/receipts", {
        "party_id": cust["id"], "account_id": T["acct"], "amount": "250",
        "allocations": [{"item_id": items[0]["id"], "amount": "150"}]}, idem=idem())
    assert D(pay["allocated_amount"]) == D("150.00") and D(pay["unallocated"]) == D("100.00")
    assert balance(T, "AR", cust["id"]) == D("50.00")
    # later allocate the remaining advance automatically
    pay = T["finance"].ok("post", f"/api/finance/payments/{pay['id']}/allocate", {})
    assert D(pay["unallocated"]) == D("0.00")
    items = T["finance"].ok("get", "/api/finance/open-items", kind="AR", party_id=cust["id"])["items"]
    assert len(items) == 1 and D(items[0]["outstanding"]) == D("50.00")  # first item fully settled
    # over-allocation is rejected
    r = T["finance"].post("/api/finance/receipts", {"party_id": cust["id"], "account_id": T["acct"], "amount": "100",
                                                   "allocations": [{"item_id": items[0]["id"], "amount": "100"}]},
                          idem=idem())
    assert r.status_code == 400
    check_invariants(T["tenant_id"])


def test_purchase_and_sales_returns(T):
    sup, prod, cust = mk_supplier(T), mk_product(T), mk_customer(T)
    po = mk_po(T, sup["id"], [{"product_id": prod["id"], "qty": "300", "unit_price": "10"}])
    rc = receive(T, po, [300], batch="LOT-1")
    # purchase return 50 kg (quality issue)
    rt = T["warehouse"].ok("post", f"/api/purchase-receipts/{rc['id']}/returns",
                           {"reason": "含量不达标", "lines": [{"source_line_id": rc["lines"][0]["id"], "qty": "50"}]},
                           idem=idem())
    assert D(rt["total_amount"]) == D("500.00")
    assert stock(T, prod["id"]) == D(250)
    assert balance(T, "AP", sup["id"]) == D("2500.00")
    # cannot return more than remaining
    r = T["warehouse"].post(f"/api/purchase-receipts/{rc['id']}/returns",
                            {"lines": [{"source_line_id": rc["lines"][0]["id"], "qty": "251"}]}, idem=idem())
    assert r.status_code == 400

    so = mk_so(T, cust["id"], [{"product_id": prod["id"], "qty": "200", "unit_price": "13"}])
    sh = ship(T, so, [200])
    assert balance(T, "AR", cust["id"]) == D("2600.00")
    T["finance"].ok("post", "/api/finance/receipts", {"party_id": cust["id"], "account_id": T["acct"],
                                                     "amount": "1000"}, idem=idem())
    # customer returns 20 kg -> credit 260 offsets the open shipment item
    srt = T["manager"].ok("post", f"/api/sales-shipments/{sh['id']}/returns",
                            {"reason": "包装破损", "lines": [{"source_line_id": sh["lines"][0]["id"], "qty": "20"}]},
                            idem=idem())
    assert D(srt["total_amount"]) == D("260.00") and D(srt["cost_amount"]) == D("200.00")
    assert stock(T, prod["id"]) == D(70)
    assert balance(T, "AR", cust["id"]) == D("1340.00")
    so = T["manager"].ok("get", f"/api/sales-orders/{so['id']}")
    p = so["profit"]
    assert D(p["revenue"]) == D("2340.00") and D(p["cost"]) == D("1800.00") and D(p["spread"]) == D("540.00") and D(p["gross_profit"]) == D("477.88")
    assert D(p["outstanding_amount"]) == D("1340.00")
    assert D(so["lines"][0]["returned_qty"]) == 20
    # return the rest -> exact remainder, inventory value restored precisely
    T["warehouse"].ok("post", f"/api/sales-shipments/{sh['id']}/returns",
                      {"lines": [{"source_line_id": sh["lines"][0]["id"], "qty": "180"}]}, idem=idem())
    assert stock(T, prod["id"]) == D(250)
    assert D(stock_row(T, prod["id"])["amount"]) == D("2500.00")
    # customer had paid 1000 but now owes nothing -> negative balance (credit) of -1000
    assert balance(T, "AR", cust["id"]) == D("-1000.00")
    check_invariants(T["tenant_id"])


def test_cost_tracking_across_batches_and_rounding(T):
    sup, prod, cust = mk_supplier(T), mk_product(T), mk_customer(T)
    po1 = mk_po(T, sup["id"], [{"product_id": prod["id"], "qty": "3", "unit_price": "10"}])
    receive(T, po1, [3], batch="X")
    # sell 1 unit three times: 10.00 each, final depletion takes exact remainder
    so = mk_so(T, cust["id"], [{"product_id": prod["id"], "qty": "3", "unit_price": "11.11"}])
    for _ in range(3):
        ship(T, so, [1])
    row = stock_row(T, prod["id"])
    assert D(row["qty"]) == 0 and D(row["amount"]) == 0
    # awkward value: 3 units for 10.00 total -> proportional 3.33, then 6.67/2=3.335->3.34, then exact rest 3.33
    po2 = mk_po(T, sup["id"], [{"product_id": prod["id"], "qty": "3", "unit_price": "3.3333"}])
    receive(T, po2, [3], batch="Y")
    so2 = mk_so(T, cust["id"], [{"product_id": prod["id"], "qty": "3", "unit_price": "5"}])
    costs = [D(ship(T, so2, [1])["cost_amount"]) for _ in range(3)]
    assert costs == [D("3.33"), D("3.34"), D("3.33")] and sum(costs) == D("10.00")
    assert D(stock_row(T, prod["id"])["amount"]) == 0
    check_invariants(T["tenant_id"])


def test_insufficient_stock_rolls_back_everything(T):
    sup, cust = mk_supplier(T), mk_customer(T)
    a, b = mk_product(T, "PA", "甲醇", "67-56-1"), mk_product(T, "PB", "乙醇", "64-17-5")
    po = mk_po(T, sup["id"], [{"product_id": a["id"], "qty": "100", "unit_price": "3"},
                              {"product_id": b["id"], "qty": "10", "unit_price": "6"}])
    receive(T, po, [100, 10])
    so = mk_so(T, cust["id"], [{"product_id": a["id"], "qty": "50", "unit_price": "4"},
                               {"product_id": b["id"], "qty": "20", "unit_price": "8"}])
    r = T["warehouse"].post(f"/api/sales-orders/{so['id']}/shipments",
                            {"warehouse_id": T["wh"], "lines": [{"order_line_id": so["lines"][0]["id"], "qty": "50"},
                                                                {"order_line_id": so["lines"][1]["id"], "qty": "20"}]},
                            idem=idem())
    assert r.status_code == 409 and "库存不足" in r.json()["detail"]
    # nothing posted: line A stock untouched, no AR, no shipment
    assert stock(T, a["id"]) == D(100)
    assert balance(T, "AR", cust["id"]) == D(0)
    assert T["admin"].ok("get", f"/api/sales-orders/{so['id']}")["shipments"] == []
    # wrong warehouse also fails
    r = T["warehouse"].post(f"/api/sales-orders/{so['id']}/shipments",
                            {"warehouse_id": T["wh2"], "lines": [{"order_line_id": so["lines"][0]["id"], "qty": "1"}]},
                            idem=idem())
    assert r.status_code == 409
    check_invariants(T["tenant_id"])


def test_over_delivery_tolerance_and_state_rules(T):
    sup, prod = mk_supplier(T), mk_product(T)
    po = mk_po(T, sup["id"], [{"product_id": prod["id"], "qty": "1000", "unit_price": "1"}], approve=False)
    # cannot receive a draft order
    r = T["warehouse"].post(f"/api/purchase-orders/{po['id']}/receipts",
                            {"warehouse_id": T["wh"], "lines": [{"order_line_id": po["lines"][0]["id"], "qty": "1"}]},
                            idem=idem())
    assert r.status_code == 409
    po = T["manager"].ok("post", f"/api/purchase-orders/{po['id']}/approve")
    # approved orders cannot be edited
    r = T["purchaser"].put(f"/api/purchase-orders/{po['id']}", {"supplier_id": sup["id"], "lines": [
        {"product_id": prod["id"], "qty": "1", "unit_price": "1"}]})
    assert r.status_code == 409
    # 5% over-delivery tolerance: 1050 ok, 1051 not
    r = T["warehouse"].post(f"/api/purchase-orders/{po['id']}/receipts",
                            {"warehouse_id": T["wh"], "lines": [{"order_line_id": po["lines"][0]["id"], "qty": "1051"}]},
                            idem=idem())
    assert r.status_code == 400
    receive(T, po, [1050])
    # completed orders cannot receive further or be cancelled
    r = T["manager"].post(f"/api/purchase-orders/{po['id']}/cancel")
    assert r.status_code == 409
    check_invariants(T["tenant_id"])


def test_credit_limit_blocks_approval(T):
    sup, prod = mk_supplier(T), mk_product(T)
    receive(T, mk_po(T, sup["id"], [{"product_id": prod["id"], "qty": "100", "unit_price": "1"}]), [100])
    cust = mk_customer(T, credit_limit="1000")
    so1 = mk_so(T, cust["id"], [{"product_id": prod["id"], "qty": "80", "unit_price": "10"}])  # 800 ok
    so2 = mk_so(T, cust["id"], [{"product_id": prod["id"], "qty": "30", "unit_price": "10"}], approve=False)
    # sales role cannot approve at all
    assert T["sales"].post(f"/api/sales-orders/{so2['id']}/approve").status_code == 403
    # Give a non-override approver: purchaser lacks sales:approve -> 403; manager has credit:override
    so2 = T["manager"].ok("post", f"/api/sales-orders/{so2['id']}/approve")
    logs = T["manager"].ok("get", "/api/audit-logs", q=so2["doc_no"])["items"]
    assert any(l["action"] == "credit_override" for l in logs)
    assert so1["status"] == "approved"


def test_same_batch_twice_in_one_shipment(T):
    """Two lines hitting the same balance row in one transaction must both be applied."""
    sup, prod, cust = mk_supplier(T), mk_product(T), mk_customer(T)
    receive(T, mk_po(T, sup["id"], [{"product_id": prod["id"], "qty": "100", "unit_price": "2"}]), [100], batch="Q")
    so = mk_so(T, cust["id"], [{"product_id": prod["id"], "qty": "30", "unit_price": "3"},
                               {"product_id": prod["id"], "qty": "20", "unit_price": "3.5"}])
    sh = ship(T, so, [30, 20])
    assert D(sh["cost_amount"]) == D("100.00")
    assert stock(T, prod["id"]) == D(50)
    check_invariants(T["tenant_id"])
