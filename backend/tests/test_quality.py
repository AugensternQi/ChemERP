"""SDS/TDS/COA, qualifications, expiry alerts, complaints with batch hold and affected-customer trace."""
from datetime import timedelta

from app.numbers import biz_today
from tests.conftest import idem
from tests.helpers import D, check_invariants, mk_customer, mk_po, mk_product, mk_so, mk_supplier, receive, ship


def test_documents_versioning_and_batch_links(T):
    sup, p = mk_supplier(T), mk_product(T)
    receive(T, mk_po(T, sup["id"], [{"product_id": p["id"], "qty": "10", "unit_price": "1"}]), [10], batch="Q1")
    v1 = T["purchaser"].ok("post", "/api/quality/documents", {"doc_type": "SDS", "product_id": p["id"], "version": "1.0"})
    v2 = T["purchaser"].ok("post", "/api/quality/documents", {"doc_type": "SDS", "product_id": p["id"], "version": "2.0"})
    assert T["purchaser"].ok("get", f"/api/quality/documents/{v1['id']}")["status"] == "superseded" and v2["status"] == "active"
    assert T["warehouse"].post("/api/quality/documents", {"doc_type": "COA", "product_id": p["id"]}).status_code == 400
    coa = T["warehouse"].ok("post", "/api/quality/documents", {"doc_type": "COA", "product_id": p["id"], "batch_no": "Q1",
                                                               "test_results": "含量 99.82%"})
    assert coa["supplier_name"] == sup["name"]  # taken from the batch master
    tr = T["manager"].ok("get", "/api/inventory/trace", product_id=p["id"], batch_no="Q1")
    assert {d["doc_type"] for d in tr["documents"]} == {"SDS", "COA"}
    assert T["finance"].post("/api/quality/documents", {"doc_type": "TDS", "product_id": p["id"]}).status_code == 403


def test_qualification_alerts(T):
    sup, cust = mk_supplier(T), mk_customer(T)
    today = biz_today()
    T["purchaser"].ok("post", "/api/quality/qualifications", {"party_type": "supplier", "party_id": sup["id"],
                      "cert_type": "hazchem_license", "cert_no": "示例危化经-001", "expiry_date": str(today + timedelta(days=20))})
    T["sales"].ok("post", "/api/quality/qualifications", {"party_type": "customer", "party_id": cust["id"],
                  "cert_type": "business_license", "expiry_date": str(today - timedelta(days=1))})
    T["manager"].ok("post", "/api/quality/qualifications", {"party_type": "company", "cert_type": "hazchem_license",
                    "expiry_date": str(today + timedelta(days=400))})
    assert T["manager"].post("/api/quality/qualifications", {"party_type": "customer", "cert_type": "iso9001"}).status_code == 400
    al = T["manager"].ok("get", "/api/quality/alerts")["items"]
    texts = [a["text"] for a in al if a["type"] == "qualification"]
    assert any(sup["name"] in t and "即将到期" in t for t in texts) and any(cust["name"] in t and "已过期" in t for t in texts)
    assert not any("本公司" in t for t in texts)
    assert len(T["sales"].ok("get", "/api/quality/qualifications", expiring_days=60)["items"]) == 2


def test_complaint_holds_batch_and_traces_affected_customers(T):
    sup, p = mk_supplier(T), mk_product(T)
    c1, c2 = mk_customer(T), mk_customer(T, name="示例客户二", code="C2")
    receive(T, mk_po(T, sup["id"], [{"product_id": p["id"], "qty": "100", "unit_price": "10"}]), [100], batch="BAD1")
    sh1 = ship(T, mk_so(T, c1["id"], [{"product_id": p["id"], "qty": "30", "unit_price": "15"}]), [30])
    ship(T, mk_so(T, c2["id"], [{"product_id": p["id"], "qty": "20", "unit_price": "15"}]), [20])
    c = T["sales"].ok("post", "/api/quality/complaints", {"customer_id": c1["id"], "product_id": p["id"], "batch_no": "BAD1",
                      "shipment_id": sh1["id"], "issue_type": "含量不达标", "severity": "high", "description": "客户检测含量 98.1%",
                      "hold_batch": True}, idem=idem())
    assert c["doc_no"].startswith("TS") and c["supplier_name"] == sup["name"]
    imp = c["impact"]
    assert imp["batch"]["status"] == "hold" and {x["customer_name"] for x in imp["customers"]} == {c1["name"], c2["name"]}
    assert D(imp["stock"][0]["qty"]) == 50
    # held batch cannot be sold
    so3 = mk_so(T, c2["id"], [{"product_id": p["id"], "qty": "5", "unit_price": "15"}])
    assert T["warehouse"].post(f"/api/sales-orders/{so3['id']}/shipments", {"warehouse_id": T["wh"], "lines": [
        {"order_line_id": so3["lines"][0]["id"], "qty": "5"}]}).status_code == 409
    url = f"/api/quality/complaints/{c['id']}"
    assert T["sales"].post(url + "/resolve").status_code == 400  # needs root cause + resolution
    T["sales"].ok("post", url + "/investigate")
    T["sales"].ok("put", url, {"root_cause": "供应商批次含量偏低", "corrective_action": "要求供应商换货，加严来料检验",
                              "resolution": "return"})
    T["sales"].ok("post", url + "/resolve")
    assert T["sales"].ok("post", url + "/close")["status"] == "closed"
    al = T["manager"].ok("get", "/api/quality/alerts")["items"]
    assert not any(a["type"] == "complaint" for a in al)
    assert any(a["type"] == "coa_missing" for a in al)
    tr = T["manager"].ok("get", "/api/inventory/trace", product_id=p["id"], batch_no="BAD1")
    assert len(tr["complaints"]) == 1
    assert T["finance"].get(url).status_code == 403
    check_invariants(T["tenant_id"])
