"""Excel data-migration imports: customers, suppliers, opening stock, opening bank/cash, history."""
import io
import json
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime

from fastapi.testclient import TestClient
from openpyxl import Workbook

from app.main import app
from tests.conftest import idem
from tests.helpers import D, check_invariants, mk_customer, mk_product, mk_so, mk_supplier, ship, stock_row


def xlsx(header, rows) -> bytes:
    wb = Workbook()
    ws = wb.active
    ws.append(header)
    for r in rows:
        ws.append(r)
    b = io.BytesIO()
    wb.save(b)
    return b.getvalue()


def upload(client, api, typ, content, dry_run=True, options=None, key=None):
    h = {"Authorization": f"Bearer {api.token}"}
    if key:
        h["Idempotency-Key"] = key
    return client.post(f"/api/imports/{typ}", headers=h, files={"file": ("导入.xlsx", content)},
                       data={"dry_run": str(dry_run).lower(), "options": json.dumps(options or {})})


CUST_H = ["客户编码*", "客户名称*", "联系人", "电话", "账期(天)", "信用额度", "业务员", "税号"]


def test_customer_import_preview_create_update_skip(client, T):
    mk_customer(T, code="KH001", name="老客户")
    content = xlsx(CUST_H, [["KH001", "老客户", "王五", "1390000", 60, 50000, "sales", ""],
                            ["KH002", "新客户甲", "赵六", None, None, None, None, "91330000MA0000000X"],
                            [1003, "数字编码客户", None, None, 15.0, "", "", None]])
    r = upload(client, T["admin"], "customers", content).json()
    assert not r["ok"] and r["errors"][0]["row"] == 2 and "已存在" in r["errors"][0]["messages"][0]
    r = upload(client, T["admin"], "customers", content, options={"on_existing": "update"}).json()
    assert r["ok"] and r["summary"]["create"] == 2 and r["summary"]["update"] == 1 and r["preview"][0]["action"] == "更新"
    assert T["admin"].ok("get", "/api/customers", q="KH002")["total"] == 0  # dry run wrote nothing
    r = upload(client, T["admin"], "customers", content, dry_run=False, options={"on_existing": "update"}, key=idem()).json()
    assert r["ok"] and r["batch"]["created_count"] == 2 and r["batch"]["updated_count"] == 1
    old = T["admin"].ok("get", "/api/customers", q="KH001")["items"][0]
    assert old["contact_name"] == "王五" and old["payment_terms_days"] == 60 and D(old["credit_limit"]) == D("50000")
    assert old["salesperson_name"] == "sales用户"
    num = T["admin"].ok("get", "/api/customers", q="1003")["items"][0]
    assert num["code"] == "1003" and num["payment_terms_days"] == 15  # Excel numbers handled
    # skip mode leaves existing untouched; blank cells never overwrite on update
    r = upload(client, T["admin"], "customers", xlsx(CUST_H, [["KH001", None, None, "", None, None, None, None]]),
               dry_run=False, options={"on_existing": "update"}).json()
    assert r["ok"]
    assert T["admin"].ok("get", "/api/customers", q="KH001")["items"][0]["contact_name"] == "王五"
    hist = T["admin"].ok("get", "/api/imports")["items"]
    assert hist[0]["import_type"] == "customers" and hist[0]["type_label"] == "客户"


def test_customer_import_validation_all_or_nothing(client, T):
    content = xlsx(CUST_H, [["A1", "合法", None, None, None, None, None, None],
                            ["A2", None, None, None, None, None, None, None],  # name missing
                            ["A1", "重复", None, None, None, None, None, None],  # dup code
                            ["A3", "账期错", None, None, 30.5, None, None, None],
                            ["A4", "额度负", None, None, None, -1, None, None],
                            ["A5", "业务员错", None, None, None, None, "nobody", None]])
    r = upload(client, T["admin"], "customers", content, dry_run=False).json()
    assert not r["ok"]
    rows = {e["row"]: " ".join(e["messages"]) for e in r["errors"]}
    assert set(rows) == {3, 4, 5, 6, 7}
    assert "名称必填" in rows[3] and "重复" in rows[4] and "0位小数" in rows[5] and "信用额度" in rows[6] and "nobody" in rows[7]
    assert T["admin"].ok("get", "/api/customers", q="A1")["total"] == 0
    # bad header
    r = upload(client, T["admin"], "customers", xlsx(["名字"], [["x"]]))
    assert r.status_code == 400 and "客户编码" in r.json()["detail"]


def test_supplier_import_and_permissions(client, T, T2):
    content = xlsx(["供应商编码*", "供应商名称*", "账期(天)", "资质证照号", "证照到期日"],
                   [["GYS501", "供应商甲", 45, "证-1", datetime(2027, 3, 31)], ["GYS502", "供应商乙", None, None, "2026/12/31"]])
    assert upload(client, T["sales"], "suppliers", content).status_code == 403
    assert upload(client, T["warehouse"], "customers", content).status_code == 403
    r = upload(client, T["purchaser"], "suppliers", content, dry_run=False).json()
    assert r["ok"] and r["batch"]["created_count"] == 2
    s = T["admin"].ok("get", "/api/suppliers", q="GYS501")["items"][0]
    assert s["license_expiry"] == "2027-03-31" and s["payment_terms_days"] == 45
    # other tenant unaffected and can import the same codes independently
    assert T2["admin"].ok("get", "/api/suppliers")["total"] == 0
    assert upload(client, T2["admin"], "suppliers", content, dry_run=False).json()["ok"]


STOCK_H = ["仓库*", "商品编码*", "商品名称", "批号", "数量*", "单位成本", "金额", "入库日期"]


def test_opening_stock_import_valuation_and_duplicates(client, T):
    a, b = mk_product(T, "PA", "甲醇", "67-56-1"), mk_product(T, "PB", "乙醇", "64-17-5")
    content = xlsx(STOCK_H, [["WH1", "PA", "甲醇", "L1", 1000, 2.35, None, "2026-11-30"],
                             ["主仓库", "PA", None, "L2", 500.5, None, 1201.20, None],     # amount wins
                             ["WH2", "PB", None, None, 300, None, None, None],            # falls back to purchase_price 4.2
                             ["WH1", "PB", None, "X", 3, 3.3333, 10.00, None]])           # 3*3.3333=10.00 consistent
    r = upload(client, T["warehouse"], "opening_stock", content).json()
    assert r["ok"], r
    assert r["summary"]["total_amount"] == "4821.20" and r["summary"]["warehouses"] == 2
    assert r["preview"][1]["unit_cost"] == "2.4000"
    r = upload(client, T["warehouse"], "opening_stock", content, dry_run=False, key=idem()).json()
    assert r["ok"] and r["batch"]["ref_doc_no"].count("TZ") == 3  # one adjustment per warehouse per date
    ra = stock_row(T, a["id"])
    assert D(ra["qty"]) == D("1500.5") and D(ra["amount"]) == D("3551.20")
    bal = T["admin"].ok("get", "/api/inventory/balances", product_id=a["id"])["items"]
    assert {x["batch_no"]: x["amount"] for x in bal} == {"L1": "2350.00", "L2": "1201.20"}
    mov = T["admin"].ok("get", "/api/inventory/movements", product_id=a["id"])["items"]
    assert all(m["move_type"] == "adjust_in" and m["partner_name"] == "期初库存" for m in mov)
    # same warehouse/product/batch cannot be imported twice
    again = upload(client, T["warehouse"], "opening_stock", xlsx(STOCK_H, [["WH1", "PA", None, "L1", 1, 1, None, None]])).json()
    assert not again["ok"] and "已导入过" in again["errors"][0]["messages"][0]
    check_invariants(T["tenant_id"])


def test_opening_stock_validation(client, T):
    mk_product(T, "PA", "甲醇", "67-56-1")
    nocost = T["admin"].ok("post", "/api/products", {"code": "PN", "name": "无价商品", "base_unit": "kg"})
    content = xlsx(STOCK_H, [["WHX", "PA", None, None, 1, 1, None, None],          # bad warehouse
                             ["WH1", "NOPE", None, None, 1, 1, None, None],        # bad product
                             ["WH1", "PA", "乙醇", None, 1, 1, None, None],         # name mismatch
                             ["WH1", "PA", None, "B", -5, 1, None, None],          # negative qty
                             ["WH1", "PA", None, "C", 10, 2, 25, None],            # inconsistent amount
                             ["WH1", "PN", None, None, 10, None, None, None],      # no cost at all
                             ["WH1", "PA", None, "D", 1.00001, 1, None, None],     # 5 decimals
                             ["WH1", "PA", None, "E", 1, 1, None, "2099-01-01"],   # future date
                             ["WH1", "PA", None, "F", 1, 1, None, None],
                             ["WH1", "PA", None, "F", 2, 1, None, None]])          # dup in file
    r = upload(client, T["warehouse"], "opening_stock", content, dry_run=False).json()
    assert not r["ok"]
    rows = {e["row"]: " ".join(e["messages"]) for e in r["errors"]}
    assert set(rows) == {2, 3, 4, 5, 6, 7, 8, 9, 11}
    assert "不存在" in rows[2] and "不存在" in rows[3] and "不一致" in rows[4] and "大于0" in rows[5]
    assert "不一致" in rows[6] and "参考进价" in rows[7] and "4位小数" in rows[8] and "晚于" in rows[9] and "重复" in rows[11]
    assert T["admin"].ok("get", "/api/inventory/movements")["total"] == 0
    assert upload(client, T["sales"], "opening_stock", content).status_code == 403


def test_opening_stock_refuses_batch_with_activity(client, T):
    sup, p, cust = mk_supplier(T), mk_product(T), mk_customer(T)
    from tests.helpers import mk_po, receive
    receive(T, mk_po(T, sup["id"], [{"product_id": p["id"], "qty": "10", "unit_price": "1"}]), [10], batch="LIVE")
    r = upload(client, T["warehouse"], "opening_stock", xlsx(STOCK_H, [["WH1", p["code"], None, "LIVE", 5, 1, None, None]])).json()
    assert not r["ok"] and "已有库存" in r["errors"][0]["messages"][0]


def test_concurrent_opening_stock_imports_post_once(client, T):
    p = mk_product(T, "PA", "甲醇", "67-56-1")
    content = xlsx(STOCK_H, [["WH1", "PA", None, "C1", 100, 2, None, None]])

    def go(_):
        return upload(TestClient(app), T["warehouse"], "opening_stock", content, dry_run=False)
    with ThreadPoolExecutor(4) as ex:
        results = [r.json() for r in ex.map(go, range(4))]
    assert sum(1 for r in results if r["ok"]) == 1
    assert all("已导入过" in r["errors"][0]["messages"][0] for r in results if not r["ok"])
    assert D(stock_row(T, p["id"])["qty"]) == D(100)
    check_invariants(T["tenant_id"])


CASH_H = ["账户名称*", "类型", "开户行", "账号", "期初余额*"]


def test_opening_cash_import_and_lock(client, T):
    content = xlsx(CASH_H, [["农行一般户", "银行", "示例农行", "6228000011112222", 125000.5], ["备用金", "现金", None, None, 3000],
                            ["基本户", "银行", None, None, 80000]])
    r = upload(client, T["finance"], "opening_cash", content, dry_run=False).json()
    assert not r["ok"] and r["errors"][0]["row"] == 4  # 基本户 exists in fixture
    r = upload(client, T["finance"], "opening_cash", content, dry_run=False, options={"on_existing": "update"}).json()
    assert r["ok"] and r["batch"]["created_count"] == 2 and r["batch"]["updated_count"] == 1
    assert r["batch"]["total_amount"] == "208000.50"
    accts = {a["name"]: a for a in T["finance"].ok("get", "/api/finance-accounts")["items"]}
    assert D(accts["基本户"]["balance"]) == D("80000") and accts["备用金"]["account_type"] == "cash"
    # once the account has payments its opening balance is locked (import and manual edit)
    sup = mk_supplier(T)
    from tests.helpers import mk_po, receive
    receive(T, mk_po(T, sup["id"], [{"product_id": mk_product(T)["id"], "qty": "10", "unit_price": "1"}]), [10])
    T["finance"].ok("post", "/api/finance/payments", {"party_id": sup["id"], "account_id": T["acct"], "amount": "10"})
    r = upload(client, T["finance"], "opening_cash", xlsx(CASH_H, [["基本户", None, None, None, 1]]),
               options={"on_existing": "update"}).json()
    assert not r["ok"] and "不能再修改" in r["errors"][0]["messages"][0]
    a = T["finance"].ok("get", f"/api/finance-accounts/{T['acct']}")
    body = {k: a[k] for k in ("name", "account_type", "bank_name", "account_no", "is_active")} | {"opening_balance": "1"}
    assert T["finance"].put(f"/api/finance-accounts/{T['acct']}", body).status_code == 409
    body["opening_balance"] = a["opening_balance"]
    body["bank_name"] = "改名银行"
    assert T["finance"].put(f"/api/finance-accounts/{T['acct']}", body).status_code == 200  # other fields still editable
    assert upload(client, T["warehouse"], "opening_cash", content).status_code == 403


def test_import_idempotency_and_templates(client, T):
    key = idem()
    content = xlsx(CUST_H, [["IDEM1", "幂等客户", None, None, None, None, None, None]])
    r1 = upload(client, T["admin"], "customers", content, dry_run=False, key=key).json()
    r2 = upload(client, T["admin"], "customers", content, dry_run=False, key=key).json()
    assert r1["batch"]["id"] == r2["batch"]["id"] and r2["duplicate"] is True
    assert T["admin"].ok("get", "/api/customers", q="IDEM1")["total"] == 1
    h = {"Authorization": f"Bearer {T['admin'].token}"}
    for t in ("customers", "suppliers", "opening_stock", "opening_cash"):
        tpl = client.get(f"/api/imports/{t}/template", headers=h)
        assert tpl.status_code == 200 and tpl.content[:2] == b"PK"
    types = T["admin"].ok("get", "/api/imports/types")["items"]
    assert {t["type"] for t in types} == {"customers", "suppliers", "opening_stock", "opening_cash"}
    assert not [t for t in T["sales"].ok("get", "/api/imports/types")["items"] if t["type"] == "opening_cash"][0]["allowed"]
    # AR/AP opening imports appear in the same history
    mk_customer(T, code="KH9", name="期初客户")
    T["finance"].ok("post", "/api/finance/opening", {"kind": "AR", "rows": [
        {"party_code": "KH9", "ref_no": "R1", "biz_date": "2026-11-01", "amount": "10"}]})
    assert "opening_ar" in {b["import_type"] for b in T["finance"].ok("get", "/api/imports")["items"]}
