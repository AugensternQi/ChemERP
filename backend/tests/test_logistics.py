"""Carriers, deliveries, tracking, proof of delivery, printable documents and PDF."""
from datetime import timedelta

from app.numbers import biz_today
from tests.conftest import idem
from tests.helpers import D, check_invariants, mk_customer, mk_po, mk_product, mk_so, mk_supplier, receive, ship


def _setup(T, hazardous=False):
    sup, cust, p = mk_supplier(T), mk_customer(T), mk_product(T)
    if hazardous:
        T["admin"].ok("put", f"/api/products/{p['id']}", {**{k: p[k] for k in ("code", "name", "base_unit", "package_unit",
                      "package_size", "purchase_price", "sale_price", "cas_no")}, "is_hazardous": True})
    receive(T, mk_po(T, sup["id"], [{"product_id": p["id"], "qty": "100", "unit_price": "10"}]), [100], batch="B1")
    so = mk_so(T, cust["id"], [{"product_id": p["id"], "unit": "桶", "qty": "4", "unit_price": "300"}])
    sh = ship(T, so, ["100"])
    return cust, p, so, sh


def test_delivery_tracking_and_pod_variance(T):
    cust, p, so, sh = _setup(T)
    prov = T["warehouse"].ok("post", "/api/logistics-providers", {"name": "示例危运物流", "hazmat_license_no": "示例-001"})
    veh = T["warehouse"].ok("post", "/api/vehicles", {"provider_id": prov["id"], "plate_no": "浙A·示例01", "is_hazmat": True})
    drv = T["warehouse"].ok("post", "/api/drivers", {"provider_id": prov["id"], "name": "示例司机"})
    d = T["warehouse"].ok("post", f"/api/sales-shipments/{sh['id']}/delivery",
                          {"provider_id": prov["id"], "vehicle_id": veh["id"], "driver_id": drv["id"]})
    assert d["status"] == "pending" and d["doc_no"].startswith("YD") and d["plate_no"] == "浙A·示例01"
    assert T["warehouse"].post(f"/api/sales-shipments/{sh['id']}/delivery", {}).status_code == 409
    T["warehouse"].ok("post", f"/api/deliveries/{d['id']}/track", {"status": "in_transit", "location": "杭州"})
    assert T["warehouse"].post(f"/api/deliveries/{d['id']}/track", {"status": "exception"}).status_code == 400
    line = d["lines"][0]["shipment_line_id"]
    d = T["warehouse"].ok("post", f"/api/deliveries/{d['id']}/sign", {"signed_by": "示例收货人", "lines": [
        {"shipment_line_id": line, "signed_qty": "99.5", "remark": "一桶轻微渗漏"}]})
    assert d["status"] == "delivered" and d["has_variance"] and d["lines"][0]["variance"]
    assert [e["status"] for e in d["events"]] == ["pending", "in_transit", "delivered"]
    assert T["warehouse"].post(f"/api/deliveries/{d['id']}/sign", {"signed_by": "x"}).status_code == 409
    assert len(T["sales"].ok("get", "/api/deliveries", status="variance")["items"]) == 1
    # POD scan as attachment
    r = T["warehouse"].c.post("/api/attachments", data={"entity_type": "delivery", "entity_id": str(d["id"]), "category": "pod"},
                              files={"file": ("签收单.jpg", b"\xff\xd8fake", "image/jpeg")},
                              headers={"Authorization": f"Bearer {T['warehouse'].token}"})
    assert r.status_code == 200, r.text
    # the posted shipment is unchanged
    assert D(T["manager"].ok("get", f"/api/sales-shipments/{sh['id']}")["total_amount"]) == D("1200.00")
    check_invariants(T["tenant_id"])


def test_hazmat_and_expired_qualifications_block_assignment(T, T2):
    cust, p, so, sh = _setup(T, hazardous=True)
    veh = T["warehouse"].ok("post", "/api/vehicles", {"plate_no": "普通车01", "is_hazmat": False})
    r = T["warehouse"].post(f"/api/sales-shipments/{sh['id']}/delivery", {"vehicle_id": veh["id"]})
    assert r.status_code == 409 and "危险化学品" in r.json()["detail"]
    drv = T["warehouse"].ok("post", "/api/drivers", {"name": "过期司机", "qualification_expiry": str(biz_today() - timedelta(days=1))})
    assert T["warehouse"].post(f"/api/sales-shipments/{sh['id']}/delivery", {"driver_id": drv["id"]}).status_code == 409
    other = T2["warehouse"].ok("post", "/api/vehicles", {"plate_no": "他户车", "is_hazmat": True})
    assert T["warehouse"].post(f"/api/sales-shipments/{sh['id']}/delivery", {"vehicle_id": other["id"]}).status_code == 404
    assert T["sales"].post("/api/vehicles", {"plate_no": "x"}).status_code == 403


def test_print_data_and_pdf(T):
    cust, p, so, sh = _setup(T)
    doc = T["warehouse"].ok("get", f"/api/print/delivery_note/{sh['id']}", with_price=True)
    assert doc["title"] == "送 货 单" and not doc["with_price"]  # warehouse cannot print prices
    r = doc["rows"][0]
    assert r["ordered"] == "4桶（100kg）" and r["delivered"] == "100" and r["settle"] == "100" and r["batch"] == "B1"
    doc = T["sales"].ok("get", f"/api/print/delivery_note/{sh['id']}", with_price=True)
    assert doc["with_price"] and doc["rows"][0]["amount"] == "1,200.00"
    so_doc = T["sales"].ok("get", f"/api/print/sales_order/{so['id']}")
    assert so_doc["totals"][1] == ["大写", "壹仟贰佰元整"]
    pdf = T["sales"].get(f"/api/print/delivery_note/{sh['id']}/pdf")
    assert pdf.status_code == 200 and pdf.content[:5] == b"%PDF-" and pdf.headers["content-type"] == "application/pdf"
    assert T["purchaser"].get(f"/api/print/sales_order/{so['id']}").status_code == 403
    assert T["sales2"].get(f"/api/print/delivery_note/{sh['id']}").status_code == 404
