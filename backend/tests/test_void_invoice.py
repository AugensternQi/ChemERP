"""Payment void (作废) and invoice registration (开票/收票)."""
from tests.conftest import idem
from tests.helpers import (D, balance, check_invariants, mk_customer, mk_po, mk_product, mk_so, mk_supplier, receive,
                           ship)


def setup_sale(T, qty="100", price="10"):
    sup, prod, cust = mk_supplier(T), mk_product(T), mk_customer(T)
    receive(T, mk_po(T, sup["id"], [{"product_id": prod["id"], "qty": "500", "unit_price": "6"}]), [500])
    so = mk_so(T, cust["id"], [{"product_id": prod["id"], "qty": qty, "unit_price": price}])
    sh = ship(T, so, [qty])
    return sup, prod, cust, so, sh


def items(T, kind, party_id, **kw):
    return T["finance"].ok("get", "/api/finance/open-items", kind=kind, party_id=party_id, outstanding_only=False, **kw)["items"]


# ------------------------------------------------------------------ payment void
def test_void_payment_reopens_items_and_restores_balances(T):
    sup, prod, cust, so, sh = setup_sale(T)  # AR 1000
    acct_before = D(T["admin"].ok("get", f"/api/finance-accounts/{T['acct']}")["balance"])
    pay = T["finance"].ok("post", "/api/finance/receipts", {"party_id": cust["id"], "account_id": T["acct"],
                                                           "amount": "1200"}, idem=idem())  # 1000 allocated + 200 advance
    assert balance(T, "AR", cust["id"]) == D("-200.00")
    assert D(items(T, "AR", cust["id"])[0]["settled_amount"]) == D("1000.00")

    # finance clerk may not void; manager may
    assert T["finance"].post(f"/api/finance/payments/{pay['id']}/void", {"reason": "录错金额"}).status_code == 403
    assert T["manager"].post(f"/api/finance/payments/{pay['id']}/void", {"reason": ""}).status_code == 422
    v = T["manager"].ok("post", f"/api/finance/payments/{pay['id']}/void", {"reason": "录错金额"})
    assert v["voided"] and v["void_reason"] == "录错金额" and D(v["allocated_amount"]) == 0 and D(v["unallocated"]) == 0
    assert all(a["reversed_at"] for a in v["allocations"])

    assert balance(T, "AR", cust["id"]) == D("1000.00")
    assert D(items(T, "AR", cust["id"])[0]["settled_amount"]) == 0
    assert D(T["admin"].ok("get", f"/api/finance-accounts/{T['acct']}")["balance"]) == acct_before
    p = T["manager"].ok("get", f"/api/sales-orders/{so['id']}")["profit"]
    assert D(p["received_amount"]) == 0 and D(p["outstanding_amount"]) == D("1000.00")
    dash = T["manager"].ok("get", "/api/dashboard")["kpi"]
    assert D(dash["receivable"]) == D("1000.00")

    # cannot void twice, cannot allocate a voided payment
    assert T["manager"].post(f"/api/finance/payments/{pay['id']}/void", {"reason": "x"}).status_code == 409
    assert T["finance"].post(f"/api/finance/payments/{pay['id']}/allocate", {}).status_code == 409

    # the re-opened item can be paid again correctly
    T["finance"].ok("post", "/api/finance/receipts", {"party_id": cust["id"], "account_id": T["acct"],
                                                     "amount": "1000"}, idem=idem())
    assert balance(T, "AR", cust["id"]) == 0
    # voided payment still listed (audit trail), flagged
    listed = T["finance"].ok("get", "/api/finance/payments", kind="receipt")["items"]
    assert any(x["id"] == pay["id"] and x["voided"] for x in listed)
    assert all(x["id"] != pay["id"] for x in T["finance"].ok("get", "/api/finance/payments", kind="receipt",
                                                              include_voided=False)["items"])
    logs = T["manager"].ok("get", "/api/audit-logs", q=pay["doc_no"])["items"]
    assert any(l["action"] == "void" for l in logs)
    check_invariants(T["tenant_id"])


def test_void_supplier_payment_and_statement(T):
    sup, prod = mk_supplier(T), mk_product(T)
    receive(T, mk_po(T, sup["id"], [{"product_id": prod["id"], "qty": "100", "unit_price": "5"}]), [100])  # AP 500
    pay = T["finance"].ok("post", "/api/finance/payments", {"party_id": sup["id"], "account_id": T["acct"],
                                                           "amount": "300"}, idem=idem())
    assert balance(T, "AP", sup["id"]) == D("200.00")
    T["admin"].ok("post", f"/api/finance/payments/{pay['id']}/void", {"reason": "重复登记"})
    assert balance(T, "AP", sup["id"]) == D("500.00")
    st = T["finance"].ok("get", "/api/finance/statement", kind="AP", party_id=sup["id"])
    types = [l["type"] for l in st["lines"]]
    assert "付款（已作废）" in types and "付款作废" in types  # original line kept, reversal line added
    assert D(st["closing_balance"]) == D("500.00")
    check_invariants(T["tenant_id"])


def test_void_payment_tenant_isolation(T, T2):
    sup, prod, cust, so, sh = setup_sale(T)
    pay = T["finance"].ok("post", "/api/finance/receipts", {"party_id": cust["id"], "account_id": T["acct"],
                                                           "amount": "100"}, idem=idem())
    assert T2["manager"].post(f"/api/finance/payments/{pay['id']}/void", {"reason": "x"}).status_code == 404
    assert balance(T, "AR", cust["id"]) == D("900.00")


def test_void_after_return_credit_keeps_credit_offset(T):
    """Voiding a payment must reverse only payment allocations, not return-credit offsets."""
    sup, prod, cust, so, sh = setup_sale(T)  # AR 1000
    pay = T["finance"].ok("post", "/api/finance/receipts", {"party_id": cust["id"], "account_id": T["acct"],
                                                           "amount": "500"}, idem=idem())
    T["manager"].ok("post", f"/api/sales-shipments/{sh['id']}/returns",
                    {"lines": [{"source_line_id": sh["lines"][0]["id"], "qty": "20"}]}, idem=idem())  # credit 200
    assert balance(T, "AR", cust["id"]) == D("300.00")
    T["manager"].ok("post", f"/api/finance/payments/{pay['id']}/void", {"reason": "银行退票"})
    assert balance(T, "AR", cust["id"]) == D("800.00")
    it = [i for i in items(T, "AR", cust["id"]) if D(i["amount"]) > 0][0]
    assert D(it["settled_amount"]) == D("200.00")  # return credit offset remains
    check_invariants(T["tenant_id"])


# ------------------------------------------------------------------ invoices
def test_sales_invoice_partial_full_and_tax_split(T):
    sup, prod, cust, so, sh = setup_sale(T, qty="100", price="11.30")  # AR 1130.00
    item = items(T, "AR", cust["id"])[0]
    body = {"direction": "out", "party_id": cust["id"], "invoice_type": "digital_special", "invoice_no": "26330000000000000001",
            "tax_rate": "0.13", "lines": [{"item_id": item["id"], "amount": "565.00"}]}
    inv = T["finance"].ok("post", "/api/finance/invoices", body, idem=idem())
    assert D(inv["total_amount"]) == D("565.00") and D(inv["tax_amount"]) == D("65.00") and D(inv["amount"]) == D("500.00")
    assert inv["doc_no"].startswith("KP")
    it = items(T, "AR", cust["id"])[0]
    assert D(it["invoiced_amount"]) == D("565.00") and D(it["uninvoiced"]) == D("565.00")
    # duplicate number rejected; over-invoicing rejected
    r = T["finance"].post("/api/finance/invoices", body, idem=idem())
    assert r.status_code == 409 and "已登记" in r.json()["detail"]
    r = T["finance"].post("/api/finance/invoices", body | {"invoice_no": "N2", "lines": [{"item_id": item["id"], "amount": "565.01"}]})
    assert r.status_code == 400
    # remainder; odd tax split still sums exactly
    inv2 = T["finance"].ok("post", "/api/finance/invoices", body | {"invoice_no": "N2", "tax_rate": "0.13",
                                                                     "lines": [{"item_id": item["id"], "amount": "565.00"}]})
    assert D(inv2["amount"]) + D(inv2["tax_amount"]) == D("565.00")
    assert items(T, "AR", cust["id"], uninvoiced_only=True) == []
    p = T["manager"].ok("get", f"/api/sales-orders/{so['id']}")["profit"]
    assert D(p["invoiced_amount"]) == D("1130.00") and D(p["uninvoiced_amount"]) == 0
    summary = [x for x in T["finance"].ok("get", "/api/finance/summary", kind="AR")["items"] if x["party_id"] == cust["id"]][0]
    assert D(summary["uninvoiced"]) == 0
    # invoices do not change balances
    assert balance(T, "AR", cust["id"]) == D("1130.00")
    check_invariants(T["tenant_id"])


def test_red_invoice_for_return_and_validation(T):
    sup, prod, cust, so, sh = setup_sale(T)  # AR 1000
    T["manager"].ok("post", f"/api/sales-shipments/{sh['id']}/returns",
                    {"lines": [{"source_line_id": sh["lines"][0]["id"], "qty": "10"}]}, idem=idem())  # credit -100
    its = items(T, "AR", cust["id"])
    pos = [i for i in its if D(i["amount"]) > 0][0]
    neg = [i for i in its if D(i["amount"]) < 0][0]
    base = {"direction": "out", "party_id": cust["id"], "invoice_no": "B1"}
    T["finance"].ok("post", "/api/finance/invoices", base | {"lines": [{"item_id": pos["id"], "amount": "1000"}]})
    # blue and red cannot be mixed; sign must match item
    assert T["finance"].post("/api/finance/invoices", base | {"invoice_no": "R1", "lines": [
        {"item_id": neg["id"], "amount": "-100"}, {"item_id": pos["id"], "amount": "1"}]}).status_code == 400
    assert T["finance"].post("/api/finance/invoices", base | {"invoice_no": "R1", "lines": [
        {"item_id": neg["id"], "amount": "100"}]}).status_code == 400
    red = T["finance"].ok("post", "/api/finance/invoices", base | {"invoice_no": "R1", "lines": [
        {"item_id": neg["id"], "amount": "-100"}]})
    assert D(red["total_amount"]) == D("-100.00") and D(red["tax_amount"]) == D("-11.50")
    # other customer's item rejected
    other = mk_customer(T, name="另一客户", code="C999")
    assert T["finance"].post("/api/finance/invoices", {"direction": "out", "party_id": other["id"], "invoice_no": "X",
                                                      "lines": [{"item_id": pos["id"], "amount": "1"}]}).status_code == 400
    check_invariants(T["tenant_id"])


def test_purchase_invoice_void_and_permissions(T, T2):
    sup, prod = mk_supplier(T), mk_product(T)
    receive(T, mk_po(T, sup["id"], [{"product_id": prod["id"], "qty": "100", "unit_price": "5"}]), [100])
    item = items(T, "AP", sup["id"])[0]
    body = {"direction": "in", "party_id": sup["id"], "invoice_type": "vat_special", "invoice_no": "044001",
            "lines": [{"item_id": item["id"], "amount": "500"}]}
    key = idem()
    inv = T["finance"].ok("post", "/api/finance/invoices", body, idem=key)
    again = T["finance"].post("/api/finance/invoices", body, idem=key)
    assert again.status_code == 200 and again.json()["id"] == inv["id"]  # idempotent
    assert inv["doc_no"].startswith("SP")
    # same invoice number from a different supplier is allowed
    sup2 = mk_supplier(T, name="另一供应商", code="S999")
    receive(T, mk_po(T, sup2["id"], [{"product_id": prod["id"], "qty": "10", "unit_price": "5"}]), [10])
    it2 = items(T, "AP", sup2["id"])[0]
    T["finance"].ok("post", "/api/finance/invoices", body | {"party_id": sup2["id"], "lines": [{"item_id": it2["id"], "amount": "50"}]})
    # permissions & isolation
    assert T["sales"].get("/api/finance/invoices", direction="in").status_code == 403
    assert T["warehouse"].post("/api/finance/invoices", body | {"invoice_no": "Z"}).status_code == 403
    assert T2["finance"].get(f"/api/finance/invoices/{inv['id']}").status_code == 404
    assert T2["manager"].post(f"/api/finance/invoices/{inv['id']}/void", {"reason": "x"}).status_code == 404
    assert T["finance"].post(f"/api/finance/invoices/{inv['id']}/void", {"reason": "x"}).status_code == 403
    # void restores the uninvoiced amount and frees the number
    v = T["manager"].ok("post", f"/api/finance/invoices/{inv['id']}/void", {"reason": "票面信息错误"})
    assert v["voided"]
    assert D(items(T, "AP", sup["id"])[0]["invoiced_amount"]) == 0
    assert T["manager"].post(f"/api/finance/invoices/{inv['id']}/void", {"reason": "x"}).status_code == 409
    T["finance"].ok("post", "/api/finance/invoices", body)  # re-register the corrected invoice with same number
    lst = T["finance"].ok("get", "/api/finance/invoices", direction="in")
    assert lst["total"] == 3 and D(lst["sum_total"]) == D("550.00")
    check_invariants(T["tenant_id"])
