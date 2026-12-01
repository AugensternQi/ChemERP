"""Inquiry -> quotation -> sales order, supplier quote -> PO, contracts, attachments."""
import os
from datetime import timedelta

from app.numbers import biz_today
from tests.conftest import idem
from tests.helpers import D, mk_customer, mk_product, mk_supplier


def test_inquiry_quote_order_and_expiry(T):
    cust, p = mk_customer(T), mk_product(T)
    inq = T["sales"].ok("post", "/api/inquiries", {"prospect_name": "新客户", "lines": [{"product_id": p["id"], "qty": "100"}]}, idem=idem())
    q = T["sales"].ok("post", "/api/quotations", {"customer_id": cust["id"], "inquiry_id": inq["id"], "lines": [
        {"product_id": p["id"], "qty": "100", "unit_price": "6.5"}]}, idem=idem())
    assert D(q["total_amount"]) == D("650.00") and q["effective_status"] == "draft"
    assert T["sales"].ok("get", f"/api/inquiries/{inq['id']}")["status"] == "quoted"
    so = T["sales"].ok("post", f"/api/quotations/{q['id']}/convert", {}, idem=idem())
    d = T["manager"].ok("get", f"/api/sales-orders/{so['id']}")
    assert d["status"] == "draft" and d["quotation_id"] == q["id"] and D(d["total_amount"]) == D("650.00")
    assert T["sales"].ok("get", f"/api/inquiries/{inq['id']}")["status"] == "won"
    past = str(biz_today() - timedelta(days=30))
    old = T["sales"].ok("post", "/api/quotations", {"customer_id": cust["id"], "quote_date": past, "valid_until": past,
                                                    "lines": [{"product_id": p["id"], "qty": "1", "unit_price": "1"}]}, idem=idem())
    assert old["effective_status"] == "expired"
    assert T["sales"].post(f"/api/quotations/{old['id']}/convert", {}).status_code == 409
    assert T["warehouse"].get("/api/quotations").status_code == 403
    assert T["sales2"].get(f"/api/quotations/{q['id']}").status_code == 404


def test_supplier_quote_contract_and_attachments(T, T2):
    sup, cust, p = mk_supplier(T), mk_customer(T), mk_product(T)
    sq = T["purchaser"].ok("post", "/api/supplier-quotes", {"supplier_id": sup["id"], "lines": [
        {"product_id": p["id"], "qty": "1000", "unit_price": "4.1", "lead_days": 7}]}, idem=idem())
    po = T["purchaser"].ok("post", f"/api/supplier-quotes/{sq['id']}/convert", {}, idem=idem())
    assert T["admin"].ok("get", f"/api/purchase-orders/{po['id']}")["supplier_quote_id"] == sq["id"]
    c = T["sales"].ok("post", "/api/contracts", {"kind": "sales", "party_id": cust["id"], "title": "年度供货合同",
                                                 "lines": [{"product_id": p["id"], "qty": "500", "unit_price": "6"}]}, idem=idem())
    assert D(c["total_amount"]) == D("3000.00")
    body = {"customer_id": cust["id"], "contract_id": c["id"], "lines": [{"product_id": p["id"], "qty": "1", "unit_price": "6"}]}
    assert T["sales"].post("/api/sales-orders", body).status_code == 409  # not active yet
    assert T["sales"].post(f"/api/contracts/{c['id']}/activate").status_code == 403
    T["manager"].ok("post", f"/api/contracts/{c['id']}/activate")
    o = T["sales"].ok("post", f"/api/contracts/{c['id']}/orders", {}, idem=idem())
    T["manager"].ok("post", f"/api/sales-orders/{o['id']}/approve")
    assert D(T["sales"].ok("get", f"/api/contracts/{c['id']}")["ordered_amount"]) == D("3000.00")
    assert T["purchaser"].get(f"/api/contracts/{c['id']}").status_code == 403
    # attachments
    files = {"file": ("合同扫描件.pdf", b"%PDF-1.4 test", "application/pdf")}
    r = T["sales"].c.post("/api/attachments", data={"entity_type": "contract", "entity_id": str(c["id"])}, files=files,
                          headers={"Authorization": f"Bearer {T['sales'].token}"})
    assert r.status_code == 200, r.text
    aid = r.json()["id"]
    bad = T["sales"].c.post("/api/attachments", data={"entity_type": "contract", "entity_id": str(c["id"])},
                            files={"file": ("x.exe", b"MZ", "application/octet-stream")},
                            headers={"Authorization": f"Bearer {T['sales'].token}"})
    assert bad.status_code == 400
    dl = T["sales"].get(f"/api/attachments/{aid}/download")
    assert dl.status_code == 200 and dl.content == b"%PDF-1.4 test"
    assert T2["admin"].get(f"/api/attachments/{aid}/download").status_code == 404
    assert T["purchaser"].get(f"/api/attachments/{aid}/download").status_code == 403
    assert len(T["sales"].ok("get", "/api/attachments", entity_type="contract", entity_id=c["id"])["items"]) == 1
    assert T["sales"].c.delete(f"/api/attachments/{aid}", headers={"Authorization": f"Bearer {T['sales'].token}"}).status_code == 200
    assert T["sales"].get(f"/api/attachments/{aid}/download").status_code == 404
