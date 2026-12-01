"""Opening AR/AP balances: validation, dry run, posting, Excel import, credits, void, permissions, isolation."""
import io

from openpyxl import Workbook

from tests.conftest import idem
from tests.helpers import D, balance, check_invariants, mk_customer, mk_po, mk_product, mk_so, mk_supplier, receive, ship


def rows_ar(c1, c2):
    return [
        {"party_code": c1["code"], "party_name": c1["name"], "ref_no": "XS-001", "biz_date": "2026-09-10",
         "due_date": "2026-10-10", "amount": "12800.00", "invoiced_amount": "12800"},
        {"party_code": c1["code"], "ref_no": "XS-002", "biz_date": "2026-11-20", "amount": "3000"},
        {"party_code": c1["code"], "ref_no": "期初预收", "biz_date": "2026-11-30", "amount": "-2000"},
        {"party_code": c2["code"], "ref_no": "期初余额", "biz_date": "2026-11-30", "amount": "5600.50"},
    ]


def test_opening_ar_dry_run_then_post(T):
    c1, c2 = mk_customer(T, code="KH001", name="甲公司", terms=45), mk_customer(T, code="KH002", name="乙公司")
    body = {"kind": "AR", "rows": rows_ar(c1, c2)}
    dry = T["finance"].ok("post", "/api/finance/opening?dry_run=true", body)
    assert dry["ok"] and dry["dry_run"] and len(dry["preview"]) == 4
    assert D(dry["summary"]["total"]) == D("19400.50") and D(dry["summary"]["credit"]) == D("-2000.00")
    assert dry["preview"][1]["due_date"] == "2027-01-04"  # 2026-11-20 + 45 days terms
    assert balance(T, "AR", c1["id"]) == 0  # dry run wrote nothing

    res = T["finance"].ok("post", "/api/finance/opening", body, idem=idem())
    assert res["ok"] and res["batch"]["doc_no"].startswith("QC") and res["batch"]["line_count"] == 4
    assert balance(T, "AR", c1["id"]) == D("13800.00")
    assert balance(T, "AR", c2["id"]) == D("5600.50")
    # advance (-2000) offset against the oldest open item automatically
    items = T["finance"].ok("get", "/api/finance/open-items", kind="AR", party_id=c1["id"], outstanding_only=False)["items"]
    xs1 = [i for i in items if i["doc_no"] == "XS-001"][0]
    assert xs1["source_label"] == "期初" and D(xs1["settled_amount"]) == D("2000.00") and xs1["due_date"] == "2026-10-10"
    assert D(xs1["invoiced_amount"]) == D("12800.00")  # declared as already invoiced
    # opening items are overdue in aging and can be paid like any receivable
    aging = {r["party_id"]: r for r in T["finance"].ok("get", "/api/finance/aging", kind="AR")["items"]}
    assert D(aging[c1["id"]]["d31_60"]) == D("10800.00")
    T["finance"].ok("post", "/api/finance/receipts", {"party_id": c1["id"], "account_id": T["acct"], "amount": "10800"},
                    idem=idem())
    assert balance(T, "AR", c1["id"]) == D("3000.00")
    st = T["finance"].ok("get", "/api/finance/statement", kind="AR", party_id=c1["id"], date_from="2026-01-01")
    assert D(st["closing_balance"]) == D("3000.00") and "期初" in [l["type"] for l in st["lines"]]
    lst = T["finance"].ok("get", "/api/finance/opening", kind="AR")
    assert lst["total"] == 4 and D(lst["valid_total"]) == D("19400.50")
    check_invariants(T["tenant_id"])


def test_opening_validation_is_all_or_nothing(T):
    c1 = mk_customer(T, code="KH001", name="甲公司")
    bad = {"kind": "AR", "rows": [
        {"party_code": "KH001", "ref_no": "A1", "biz_date": "2026-11-01", "amount": "100"},           # ok
        {"party_code": "NOPE", "ref_no": "A2", "biz_date": "2026-11-01", "amount": "100"},            # unknown party
        {"party_code": "KH001", "party_name": "别的公司", "ref_no": "A3", "biz_date": "2026-11-01", "amount": "1"},  # name mismatch
        {"party_code": "KH001", "ref_no": "A1", "biz_date": "2026-11-01", "amount": "100"},           # dup in file
        {"party_code": "KH001", "ref_no": "A4", "biz_date": "2026/11/01", "amount": "1.005"},        # 3 decimals
        {"party_code": "KH001", "ref_no": "A5", "biz_date": "2099-01-01", "amount": "abc"},          # future + NaN
        {"party_code": "KH001", "ref_no": "", "amount": "0"},                                          # missing stuff
        {"party_code": "KH001", "ref_no": "A6", "biz_date": "2026-11-01", "amount": "100", "invoiced_amount": "150"},
    ]}
    res = T["finance"].ok("post", "/api/finance/opening", bad, idem=idem())
    assert not res["ok"]
    rows = {e["row"]: " ".join(e["messages"]) for e in res["errors"]}
    assert set(rows) == {2, 3, 4, 5, 6, 7, 8}
    assert "不存在" in rows[2] and "不一致" in rows[3] and "重复" in rows[4] and "2位小数" in rows[5]
    assert "晚于今天" in rows[6] and "有效数字" in rows[6] and "原单号必填" in rows[7] and "单据日期必填" in rows[7]
    assert "已开票金额" in rows[8]
    assert balance(T, "AR", c1["id"]) == 0
    assert T["finance"].ok("get", "/api/finance/opening", kind="AR")["total"] == 0


def test_opening_duplicate_import_and_idempotency(T):
    c1 = mk_customer(T, code="KH001", name="甲公司")
    body = {"kind": "AR", "rows": [{"party_code": "KH001", "ref_no": "期初余额", "biz_date": "2026-11-30", "amount": "500"}]}
    key = idem()
    r1 = T["finance"].ok("post", "/api/finance/opening", body, idem=key)
    r2 = T["finance"].ok("post", "/api/finance/opening", body, idem=key)  # same request retried
    assert r1["batch"]["id"] == r2["batch"]["id"] and r2["created"] is False
    r3 = T["finance"].ok("post", "/api/finance/opening", body, idem=idem())  # same data, new submission
    assert not r3["ok"] and "已导入过" in r3["errors"][0]["messages"][0]
    assert balance(T, "AR", c1["id"]) == D("500.00")


def test_opening_create_missing_parties_and_ap(T):
    body = {"kind": "AP", "create_missing": True, "rows": [
        {"party_code": "GYS900", "party_name": "新供应商甲", "ref_no": "CG-01", "biz_date": "2026-10-01", "amount": "8000"},
        {"party_code": "GYS900", "party_name": "新供应商甲", "ref_no": "CG-02", "biz_date": "2026-10-05", "amount": "2000"},
        {"party_code": "GYS901", "ref_no": "CG-03", "biz_date": "2026-10-05", "amount": "1"},  # no name -> cannot create
    ]}
    res = T["admin"].ok("post", "/api/finance/opening", body)  # auto-create needs supplier:write
    assert not res["ok"] and res["errors"][0]["row"] == 3
    body["rows"].pop()
    res = T["admin"].ok("post", "/api/finance/opening", body)
    assert res["ok"] and res["summary"]["new_parties"] == [["GYS900", "新供应商甲"]]
    sup = [s for s in T["admin"].ok("get", "/api/suppliers", q="GYS900")["items"]][0]
    assert balance(T, "AP", sup["id"]) == D("10000.00")
    # finance clerks lack customer:write, so they may not auto-create customers via import
    r = T["finance"].post("/api/finance/opening", {"kind": "AR", "create_missing": True, "rows": body["rows"]})
    assert r.status_code == 403
    check_invariants(T["tenant_id"])


def test_opening_excel_import_and_template(T, client):
    c1 = mk_customer(T, code="KH001", name="甲公司")
    tpl = client.get("/api/finance/opening/template", params={"kind": "AR"},
                     headers={"Authorization": f"Bearer {T['finance'].token}"})
    assert tpl.status_code == 200 and tpl.content[:2] == b"PK"
    wb = Workbook()
    ws = wb.active
    ws.append(["客户编码", "客户名称", "原单号", "单据日期", "到期日", "应收金额", "已开票金额", "备注"])
    from datetime import datetime
    ws.append(["KH001", "甲公司", "XS-9", datetime(2026, 10, 1), None, 1234.56, None, "旧系统"])
    ws.append([None, None, None, None, None, None, None, None])  # blank line skipped
    ws.append(["KH001", None, "XS-10", "2026-10-02", None, 0.1, None, None])
    ws.append(["KH404", None, "XS-11", "2026-10-02", None, 5, None, None])
    buf = io.BytesIO()
    wb.save(buf)
    h = {"Authorization": f"Bearer {T['finance'].token}"}
    files = {"file": ("期初应收.xlsx", buf.getvalue(), "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet")}
    r = client.post("/api/finance/opening/import", data={"kind": "AR", "dry_run": "true"}, files=files, headers=h).json()
    assert not r["ok"] and r["errors"][0]["row"] == 5  # Excel row number, blank row accounted for
    ws.delete_rows(5)
    buf = io.BytesIO()
    wb.save(buf)
    files = {"file": ("期初应收.xlsx", buf.getvalue(), "application/octet-stream")}
    r = client.post("/api/finance/opening/import", data={"kind": "AR", "dry_run": "false"}, files=files,
                    headers=h | {"Idempotency-Key": idem()}).json()
    assert r["ok"], r
    assert balance(T, "AR", c1["id"]) == D("1234.66")  # float cells converted exactly
    ob = T["finance"].ok("get", "/api/finance/opening", kind="AR")["items"]
    assert {o["ref_no"] for o in ob} == {"XS-9", "XS-10"} and ob[0]["due_date"] == "2026-11-01"
    # wrong header
    wb2 = Workbook()
    wb2.active.append(["随便", "列"])
    b2 = io.BytesIO()
    wb2.save(b2)
    r = client.post("/api/finance/opening/import", data={"kind": "AR"}, files={"file": ("x.xlsx", b2.getvalue())}, headers=h)
    assert r.status_code == 400 and "表头" in r.json()["detail"]


def test_opening_void(T):
    c1 = mk_customer(T, code="KH001", name="甲公司")
    T["finance"].ok("post", "/api/finance/opening", {"kind": "AR", "rows": [
        {"party_code": "KH001", "ref_no": "A", "biz_date": "2026-11-01", "amount": "1000", "invoiced_amount": "400"},
        {"party_code": "KH001", "ref_no": "B", "biz_date": "2026-11-01", "amount": "700"},
        {"party_code": "KH001", "ref_no": "PRE", "biz_date": "2026-11-02", "amount": "-300"},
    ]})
    ob = {o["ref_no"]: o for o in T["finance"].ok("get", "/api/finance/opening", kind="AR")["items"]}
    # A received the -300 credit offset -> cannot void until that changes; B is untouched -> voidable
    assert T["finance"].post(f"/api/finance/opening/{ob['A']['id']}/void", {"reason": "x"}).status_code == 409
    assert T["sales"].post(f"/api/finance/opening/{ob['B']['id']}/void", {"reason": "x"}).status_code == 403
    assert balance(T, "AR", c1["id"]) == D("1400.00")  # 1000 + 700 - 300
    T["finance"].ok("post", f"/api/finance/opening/{ob['B']['id']}/void", {"reason": "重复录入"})
    assert balance(T, "AR", c1["id"]) == D("700.00")
    assert T["finance"].post(f"/api/finance/opening/{ob['B']['id']}/void", {"reason": "x"}).status_code == 409
    # after void the same ref_no can be imported again (corrected amount)
    T["finance"].ok("post", "/api/finance/opening", {"kind": "AR", "rows": [
        {"party_code": "KH001", "ref_no": "B", "biz_date": "2026-11-01", "amount": "750"}]})
    assert balance(T, "AR", c1["id"]) == D("1450.00")
    summary = [x for x in T["finance"].ok("get", "/api/finance/summary", kind="AR")["items"] if x["party_id"] == c1["id"]][0]
    # A 1000-400 invoiced, PRE -300 (red invoice pending), voided B nets to 0, new B 750
    assert D(summary["uninvoiced"]) == D("1050.00")
    check_invariants(T["tenant_id"])


def test_apply_credits_after_opening_advance(T):
    """A carried-over advance with no open items yet is offset once shipments exist."""
    sup, prod, c1 = mk_supplier(T), mk_product(T), mk_customer(T, code="KH001", name="甲公司")
    T["finance"].ok("post", "/api/finance/opening", {"kind": "AR", "rows": [
        {"party_code": "KH001", "ref_no": "预收", "biz_date": "2026-11-01", "amount": "-500"}]})
    receive(T, mk_po(T, sup["id"], [{"product_id": prod["id"], "qty": "100", "unit_price": "5"}]), [100])
    ship(T, mk_so(T, c1["id"], [{"product_id": prod["id"], "qty": "100", "unit_price": "8"}]), [100])  # AR +800
    assert balance(T, "AR", c1["id"]) == D("300.00")
    r = T["finance"].ok("post", "/api/finance/apply-credits", {"kind": "AR", "party_id": c1["id"]})
    assert D(r["applied"]) == D("500.00")
    items = T["finance"].ok("get", "/api/finance/open-items", kind="AR", party_id=c1["id"])["items"]
    assert len(items) == 1 and D(items[0]["outstanding"]) == D("300.00")
    assert balance(T, "AR", c1["id"]) == D("300.00")
    check_invariants(T["tenant_id"])


def test_opening_permissions_and_isolation(T, T2):
    mk_customer(T, code="KH001", name="甲公司")
    body = {"kind": "AR", "rows": [{"party_code": "KH001", "ref_no": "X", "biz_date": "2026-11-01", "amount": "1"}]}
    assert T["sales"].post("/api/finance/opening", body).status_code == 403
    assert T["warehouse"].post("/api/finance/opening", body).status_code == 403
    # tenant B cannot reach tenant A's customer by code
    r = T2["finance"].ok("post", "/api/finance/opening", body)
    assert not r["ok"] and "不存在" in r["errors"][0]["messages"][0]
    T["finance"].ok("post", "/api/finance/opening", body)
    ob = T["finance"].ok("get", "/api/finance/opening", kind="AR")["items"][0]
    assert T2["finance"].ok("get", "/api/finance/opening", kind="AR")["total"] == 0
    assert T2["finance"].post(f"/api/finance/opening/{ob['id']}/void", {"reason": "x"}).status_code == 404
