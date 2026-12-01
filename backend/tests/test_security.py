"""Authentication, role permissions, record-level visibility, cost visibility and tenant isolation."""
from tests.conftest import Api, idem
from tests.helpers import D, mk_customer, mk_po, mk_product, mk_so, mk_supplier, receive, ship


def test_requires_authentication(client):
    for url in ("/api/products", "/api/sales-orders", "/api/finance/summary?kind=AR", "/api/dashboard"):
        assert client.get(url).status_code == 401
    assert client.get("/api/products", headers={"Authorization": "Bearer garbage"}).status_code == 401
    assert client.post("/api/auth/login", json={"tenant_code": "x", "username": "admin",
                                                 "password": "nope"}).status_code == 401


def test_wrong_password_rejected(client, T):
    r = client.post("/api/auth/login", json={"tenant_code": T["code"], "username": "admin", "password": "wrong"})
    assert r.status_code == 401


def test_role_permissions_enforced_in_backend(T):
    sup, prod, cust = mk_supplier(T), mk_product(T), mk_customer(T)
    po = mk_po(T, sup["id"], [{"product_id": prod["id"], "qty": "10", "unit_price": "1"}], approve=False)
    # purchaser can create but not approve
    assert T["purchaser"].post(f"/api/purchase-orders/{po['id']}/approve").status_code == 403
    # sales cannot see purchase or finance, nor receive goods, nor create products
    assert T["sales"].get("/api/purchase-orders").status_code == 403
    assert T["sales"].get("/api/finance/summary", kind="AR").status_code == 403
    assert T["sales"].post("/api/finance/receipts", {"party_id": cust["id"], "account_id": T["acct"],
                                                    "amount": "1"}).status_code == 403
    assert T["sales"].post("/api/products", {"code": "X", "name": "X"}).status_code == 403
    # warehouse cannot create orders or record payments
    assert T["warehouse"].post("/api/sales-orders", {"customer_id": cust["id"], "lines": [
        {"product_id": prod["id"], "qty": "1", "unit_price": "1"}]}).status_code == 403
    assert T["warehouse"].get("/api/audit-logs").status_code == 403
    # only admin manages users
    assert T["manager"].post("/api/users", {"username": "x1", "display_name": "x", "role": "admin",
                                            "password": "123456"}).status_code == 403
    assert T["admin"].post("/api/users", {"username": "newbie", "display_name": "新人", "role": "sales",
                                          "password": "123456"}).status_code == 201


def test_cost_fields_hidden_without_cost_permission(T):
    sup, prod, cust = mk_supplier(T), mk_product(T), mk_customer(T)
    receive(T, mk_po(T, sup["id"], [{"product_id": prod["id"], "qty": "10", "unit_price": "4"}]), [10])
    so = mk_so(T, cust["id"], [{"product_id": prod["id"], "qty": "5", "unit_price": "6"}])
    ship(T, so, [5])
    p = T["sales"].ok("get", f"/api/products/{prod['id']}")
    assert "purchase_price" not in p and "sale_price" in p
    d = T["sales"].ok("get", f"/api/sales-orders/{so['id']}")
    assert "expected_cost" not in d and "gross_profit" not in d["profit"] and "cost" not in d["profit"]
    assert all("ref_unit_cost" not in l for l in d["lines"])
    assert all("cost_amount" not in s for s in d["shipments"])
    inv = T["sales"].ok("get", "/api/inventory/summary")["items"][0]
    assert "amount" not in inv and "avg_cost" not in inv
    dash = T["sales"].ok("get", "/api/dashboard")["kpi"]
    assert "gross_profit_month" not in dash and "inventory_value" not in dash and "receivable" not in dash
    # sales cannot overwrite purchase price through update either
    body = {k: p[k] for k in ("code", "name", "base_unit")} | {"purchase_price": "0.01"}
    T["sales"].put(f"/api/products/{prod['id']}", body)  # 403 anyway (no product:write)
    assert D(T["admin"].ok("get", f"/api/products/{prod['id']}")["purchase_price"]) == D("4.2")


def test_sales_record_level_visibility(T):
    sup, prod, cust = mk_supplier(T), mk_product(T), mk_customer(T)
    mine = mk_so(T, cust["id"], [{"product_id": prod["id"], "qty": "1", "unit_price": "1"}], approve=False,
                 user="sales")
    other = mk_so(T, cust["id"], [{"product_id": prod["id"], "qty": "1", "unit_price": "1"}], approve=False,
                  user="sales2")
    ids = {o["id"] for o in T["sales"].ok("get", "/api/sales-orders")["items"]}
    assert mine["id"] in ids and other["id"] not in ids
    assert T["sales"].get(f"/api/sales-orders/{other['id']}").status_code == 404
    assert T["sales"].put(f"/api/sales-orders/{other['id']}", {"customer_id": cust["id"], "lines": [
        {"product_id": prod["id"], "qty": "9", "unit_price": "9"}]}).status_code == 404
    # managers see all
    ids = {o["id"] for o in T["manager"].ok("get", "/api/sales-orders")["items"]}
    assert {mine["id"], other["id"]} <= ids


def test_cross_tenant_isolation(T, T2):
    sup, prod, cust = mk_supplier(T), mk_product(T), mk_customer(T)
    po = mk_po(T, sup["id"], [{"product_id": prod["id"], "qty": "10", "unit_price": "1"}])
    rc = receive(T, po, [10])
    so = mk_so(T, cust["id"], [{"product_id": prod["id"], "qty": "5", "unit_price": "2"}])
    sh = ship(T, so, [5])
    B = T2["admin"]
    # direct reads by id
    for url in (f"/api/products/{prod['id']}", f"/api/customers/{cust['id']}", f"/api/suppliers/{sup['id']}",
                f"/api/purchase-orders/{po['id']}", f"/api/sales-orders/{so['id']}",
                f"/api/purchase-receipts/{rc['id']}", f"/api/sales-shipments/{sh['id']}",
                f"/api/warehouses/{T['wh']}", f"/api/finance-accounts/{T['acct']}"):
        assert B.get(url).status_code == 404, url
    # lists do not leak
    assert B.ok("get", "/api/products")["total"] == 0
    assert B.ok("get", "/api/sales-orders")["total"] == 0
    assert B.ok("get", "/api/inventory/movements")["total"] == 0
    assert B.ok("get", "/api/finance/open-items", kind="AR")["total"] == 0
    assert B.ok("get", "/api/search", q="冰醋酸")["items"] == []
    # writes / references to foreign ids are rejected
    assert B.put(f"/api/products/{prod['id']}", {"code": "H", "name": "hijack"}).status_code == 404
    assert B.post(f"/api/purchase-orders/{po['id']}/approve").status_code == 404
    assert B.post(f"/api/sales-orders/{so['id']}/shipments", {"warehouse_id": T2["wh"], "lines": [
        {"order_line_id": so["lines"][0]["id"], "qty": "1"}]}).status_code == 404
    assert B.post(f"/api/sales-shipments/{sh['id']}/returns", {"lines": [
        {"source_line_id": sh["lines"][0]["id"], "qty": "1"}]}).status_code == 404
    own_sup = mk_supplier(T2)
    r = B.post("/api/purchase-orders", {"supplier_id": own_sup["id"], "lines": [
        {"product_id": prod["id"], "qty": "1", "unit_price": "1"}]})
    assert r.status_code == 404  # foreign product id
    own_prod = mk_product(T2)
    own_po = mk_po(T2, own_sup["id"], [{"product_id": own_prod["id"], "qty": "1", "unit_price": "1"}])
    r = T2["warehouse"].post(f"/api/purchase-orders/{own_po['id']}/receipts", {"warehouse_id": T["wh"], "lines": [
        {"order_line_id": own_po["lines"][0]["id"], "qty": "1"}]})
    assert r.status_code == 404  # foreign warehouse
    r = T2["finance"].post("/api/finance/receipts", {"party_id": cust["id"], "account_id": T2["acct"], "amount": "1"})
    assert r.status_code == 404  # foreign customer
    # an order line from tenant A cannot be received through tenant B's order
    r = T2["warehouse"].post(f"/api/purchase-orders/{own_po['id']}/receipts", {"warehouse_id": T2["wh"], "lines": [
        {"order_line_id": po["lines"][0]["id"], "qty": "1"}]})
    assert r.status_code == 400
    # tenant A's data unchanged
    assert T["admin"].ok("get", f"/api/products/{prod['id']}")["name"] == "冰醋酸"


def test_token_from_other_tenant_user_id_mismatch(client, T, T2):
    """A forged token claiming another tenant for an existing user is rejected."""
    from app.security import create_token
    me = T["admin"].ok("get", "/api/auth/me")
    forged = create_token(me["id"], T2["tenant_id"])
    assert Api(client, forged).get("/api/products").status_code == 401
