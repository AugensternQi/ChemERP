"""Duplicate submission prevention and concurrent posting safety."""
from concurrent.futures import ThreadPoolExecutor

from fastapi.testclient import TestClient

from app.main import app
from tests.conftest import Api, idem
from tests.helpers import D, balance, check_invariants, mk_customer, mk_po, mk_product, mk_so, mk_supplier, receive, stock


def test_duplicate_submission_same_key_posts_once(T):
    sup, prod = mk_supplier(T), mk_product(T)
    po = mk_po(T, sup["id"], [{"product_id": prod["id"], "qty": "100", "unit_price": "5"}])
    key = idem()
    body = {"warehouse_id": T["wh"], "lines": [{"order_line_id": po["lines"][0]["id"], "qty": "40"}]}
    r1 = T["warehouse"].post(f"/api/purchase-orders/{po['id']}/receipts", body, idem=key)
    r2 = T["warehouse"].post(f"/api/purchase-orders/{po['id']}/receipts", body, idem=key)
    assert r1.status_code == 201 and r2.status_code == 200
    assert r1.json()["id"] == r2.json()["id"]
    assert stock(T, prod["id"]) == D(40)
    assert balance(T, "AP", sup["id"]) == D("200.00")
    # same for payments and orders
    k2 = idem()
    body = {"party_id": sup["id"], "account_id": T["acct"], "amount": "50"}
    p1 = T["finance"].post("/api/finance/payments", body, idem=k2)
    p2 = T["finance"].post("/api/finance/payments", body, idem=k2)
    assert p1.json()["id"] == p2.json()["id"]
    assert balance(T, "AP", sup["id"]) == D("150.00")
    check_invariants(T["tenant_id"])


def test_concurrent_duplicate_submission(T):
    sup, prod = mk_supplier(T), mk_product(T)
    po = mk_po(T, sup["id"], [{"product_id": prod["id"], "qty": "100", "unit_price": "5"}])
    key = idem()
    body = {"warehouse_id": T["wh"], "lines": [{"order_line_id": po["lines"][0]["id"], "qty": "10"}]}
    token = T["warehouse"].token

    def go(_):
        return Api(TestClient(app), token).post(f"/api/purchase-orders/{po['id']}/receipts", body, idem=key)

    with ThreadPoolExecutor(8) as ex:
        results = list(ex.map(go, range(8)))
    assert all(r.status_code in (200, 201) for r in results), [r.text for r in results]
    assert len({r.json()["id"] for r in results}) == 1
    assert stock(T, prod["id"]) == D(10)
    check_invariants(T["tenant_id"])


def test_concurrent_shipments_cannot_oversell(T):
    sup, prod, cust = mk_supplier(T), mk_product(T), mk_customer(T)
    receive(T, mk_po(T, sup["id"], [{"product_id": prod["id"], "qty": "100", "unit_price": "1"}]), [100])
    orders = [mk_so(T, cust["id"], [{"product_id": prod["id"], "qty": "30", "unit_price": "2"}]) for _ in range(6)]
    token = T["warehouse"].token

    def go(so):
        return Api(TestClient(app), token).post(
            f"/api/sales-orders/{so['id']}/shipments",
            {"warehouse_id": T["wh"], "lines": [{"order_line_id": so["lines"][0]["id"], "qty": "30"}]}, idem=idem())

    with ThreadPoolExecutor(6) as ex:
        results = list(ex.map(go, orders))
    ok = [r for r in results if r.status_code == 201]
    assert len(ok) == 3, [r.status_code for r in results]  # 3 x 30 = 90 <= 100
    assert all(r.status_code == 409 for r in results if r.status_code != 201)
    assert stock(T, prod["id"]) == D(10)
    assert balance(T, "AR", cust["id"]) == D("180.00")
    check_invariants(T["tenant_id"])


def test_concurrent_payments_cannot_overallocate(T):
    sup, prod, cust = mk_supplier(T), mk_product(T), mk_customer(T)
    receive(T, mk_po(T, sup["id"], [{"product_id": prod["id"], "qty": "10", "unit_price": "1"}]), [10])
    so = mk_so(T, cust["id"], [{"product_id": prod["id"], "qty": "10", "unit_price": "10"}])
    from tests.helpers import ship
    ship(T, so, [10])
    item = T["finance"].ok("get", "/api/finance/open-items", kind="AR", party_id=cust["id"])["items"][0]
    token = T["finance"].token

    def go(_):
        return Api(TestClient(app), token).post("/api/finance/receipts", {
            "party_id": cust["id"], "account_id": T["acct"], "amount": "60",
            "allocations": [{"item_id": item["id"], "amount": "60"}]}, idem=idem())

    with ThreadPoolExecutor(4) as ex:
        results = list(ex.map(go, range(4)))
    assert sum(r.status_code == 201 for r in results) == 1  # 60 + 60 > 100
    check_invariants(T["tenant_id"])
