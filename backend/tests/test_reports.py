"""BI reports: figures reconcile with documents; permissions; drill-down; risk alerts."""
from datetime import timedelta

from app.numbers import biz_today
from tests.conftest import idem
from tests.helpers import D, mk_customer, mk_po, mk_product, mk_so, mk_supplier, receive, ship


def _data(T):
    s1, s2 = mk_supplier(T), mk_supplier(T, name="示例供应商二", code="S2")
    c1, c2 = mk_customer(T), mk_customer(T, name="示例客户二", code="C2")
    p, p2 = mk_product(T), mk_product(T, code="P2", name="乙醇", cas="64-17-5")
    receive(T, mk_po(T, s1["id"], [{"product_id": p["id"], "qty": "100", "unit_price": "10"}]), [100])
    receive(T, mk_po(T, s2["id"], [{"product_id": p["id"], "qty": "50", "unit_price": "9"}]), [50])
    receive(T, mk_po(T, s1["id"], [{"product_id": p2["id"], "qty": "100", "unit_price": "5"}]), [100])
    ship(T, mk_so(T, c1["id"], [{"product_id": p["id"], "qty": "60", "unit_price": "15"}]), [60])
    ship(T, mk_so(T, c2["id"], [{"product_id": p2["id"], "qty": "40", "unit_price": "4"}]), [40])  # loss-making
    return s1, s2, c1, c2, p, p2


def test_trend_profitability_and_drill_reconcile(T):
    s1, s2, c1, c2, p, p2 = _data(T)
    tr = T["manager"].ok("get", "/api/reports/sales-trend", granularity="day")
    assert sum(D(x["revenue"]) for x in tr["series"]) == D("1060.00") == D(tr["totals"]["revenue"])
    pr = T["manager"].ok("get", "/api/reports/profitability", dim="product")
    rows = {r["key"]: r for r in pr["items"]}
    assert D(rows[p["id"]]["spread"]) == D("320.00")  # 900 - 60 × moving avg (1450/150)
    assert D(rows[p2["id"]]["spread"]) == D("-40.00")
    assert sum(D(r["gross_profit"]) for r in pr["items"]) == D(pr["totals"]["gross_profit"])
    cust = T["manager"].ok("get", "/api/reports/profitability", dim="customer")
    assert {r["name"] for r in cust["items"]} == {c1["name"], c2["name"]}
    dr = T["manager"].ok("get", "/api/reports/drill", dim="customer", key=c2["id"])
    assert len(dr["items"]) == 1 and D(dr["items"][0]["amount"]) == D("160.00") and dr["items"][0]["doc_no"].startswith("CK")
    # permissions: sales sees revenue only for own orders, no profit
    assert T["sales"].get("/api/reports/profitability").status_code == 403
    st = T["sales"].ok("get", "/api/reports/sales-trend")
    assert "gross_profit" not in st["series"][0] and "gross_profit" not in st["totals"]
    assert T["purchaser"].get("/api/reports/sales-trend").status_code == 403
    assert T["sales2"].ok("get", "/api/reports/sales-trend")["totals"]["revenue"] == "0.00"


def test_supplier_prices_turnover_valuation_collections(T):
    s1, s2, c1, c2, p, p2 = _data(T)
    T["purchaser"].ok("post", "/api/supplier-quotes", {"supplier_id": s2["id"], "lines": [
        {"product_id": p["id"], "unit": "桶", "qty": "40", "unit_price": "220"}]}, idem=idem())
    sp = T["purchaser"].ok("get", "/api/reports/supplier-prices", product_id=p["id"])
    by = {r["supplier_name"]: r for r in sp["items"]}
    assert D(by[s1["name"]]["last_price"]) == 10 and D(by[s2["name"]]["quote_price"]) == D("8.8")
    assert sp["best_supplier_id"] == s2["id"]
    assert T["sales"].get("/api/reports/supplier-prices", product_id=p["id"]).status_code == 403
    inv = T["manager"].ok("get", "/api/reports/inventory-turnover")
    r = {x["product_id"]: x for x in inv["items"]}[p["id"]]
    assert D(r["cogs"]) > 0 and D(r["closing_qty"]) == 90
    val = T["manager"].ok("get", "/api/reports/inventory-valuation")
    summary_total = sum(D(x.get("amount", 0)) for x in T["admin"].ok("get", "/api/inventory/summary", page_size=500)["items"])
    assert D(val["total"]) == summary_total
    past = T["manager"].ok("get", "/api/reports/inventory-valuation", as_of=str(biz_today() - timedelta(days=1)))
    assert D(past["total"]) == 0
    T["finance"].ok("post", "/api/finance/receipts", {"party_id": c1["id"], "account_id": T["acct"], "amount": "500"}, idem=idem())
    col = T["finance"].ok("get", "/api/reports/collections")
    assert D(col["totals"]["received"]) == D("500.00") and D(col["totals"]["ar_balance"]) == D("560.00")
    perf = T["manager"].ok("get", "/api/reports/salesperson")
    assert sum(D(x["revenue"]) for x in perf["items"]) == D("1060.00")


def test_risk_alerts_and_dashboard(T):
    s1, s2, c1, c2, p, p2 = _data(T)
    so = T["sales"].ok("post", "/api/sales-orders", {"customer_id": c1["id"], "delivery_date": str(biz_today() - timedelta(days=2)),
                                                     "lines": [{"product_id": p["id"], "qty": "1", "unit_price": "15"}]}, idem=idem())
    T["manager"].ok("post", f"/api/sales-orders/{so['id']}/approve")
    items = T["manager"].ok("get", "/api/reports/risk-alerts")["items"]
    cats = {i["category"] for i in items}
    assert {"margin", "delivery"} <= cats
    assert items[0]["level"] == "error"  # loss-making order first
    dash = T["manager"].ok("get", "/api/dashboard")
    assert any(a["type"] == "margin" for a in dash["alerts"])
    w = T["warehouse"].ok("get", "/api/reports/risk-alerts")["items"]
    assert not any(i["category"] in ("margin", "receivable", "credit") for i in w)
