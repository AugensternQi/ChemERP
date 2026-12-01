"""Excel data-migration imports (customers, suppliers, opening stock, opening bank/cash). See DECISIONS D-13.

Every import: parse -> validate all rows -> (dry run: report) | (post: write everything in ONE transaction).
Nothing is written if any row fails. Imports of the same type are serialized per tenant (advisory lock) so two
concurrent uploads cannot both pass duplicate checks. Each posted import is recorded in import_batches.
"""
from collections.abc import Callable
from dataclasses import dataclass, field
from datetime import date, datetime
from decimal import Decimal, InvalidOperation
from typing import Any

from pydantic import ValidationError
from sqlalchemy import func, select, text

from app.deps import Ctx
from app.models import (Customer, FinanceAccount, ImportBatch, InventoryAdjustment, InventoryAdjustmentLine,
                        InventoryBalance, Payment, Product, Supplier, User, Warehouse)
from app.numbers import ZERO, biz_today, line_amount, money, qty as q4
from app.schemas.master import CustomerIn, FinanceAccountIn, SupplierIn
from app.schemas.trade import AdjustmentIn
from app.services.common import BizError, audit, next_doc_no

MAX_ROWS = 5000


# ------------------------------------------------------------------ cell parsers
def blank(v) -> bool:
    return v is None or (isinstance(v, str) and not v.strip())


def to_str(v) -> str | None:
    if blank(v):
        return None
    if isinstance(v, float) and v.is_integer():
        v = int(v)  # Excel numeric codes like 1001.0
    return str(v).strip()


def to_dec(v, label: str, errs: list[str], places: int = 2) -> Decimal | None:
    if blank(v):
        return None
    try:
        d = Decimal(str(v).strip().replace(",", "").replace("¥", "").replace("￥", ""))
    except InvalidOperation:
        errs.append(f"{label}不是有效数字")
        return None
    q = Decimal(1).scaleb(-places)
    if not d.is_finite() or abs(d) >= Decimal("1e14") or d != d.quantize(q):
        errs.append(f"{label}最多{places}位小数")
        return None
    return d.quantize(q)


def to_int(v, label: str, errs: list[str]) -> int | None:
    d = to_dec(v, label, errs, 0)
    return int(d) if d is not None else None


def to_date(v, label: str, errs: list[str]) -> date | None:
    if blank(v):
        return None
    if isinstance(v, datetime):
        return v.date()
    if isinstance(v, date):
        return v
    s = str(v).strip().replace("/", "-").replace(".", "-")
    try:
        return date.fromisoformat(s if "-" in s else f"{s[:4]}-{s[4:6]}-{s[6:8]}")
    except ValueError:
        errs.append(f"{label}格式应为 YYYY-MM-DD")
        return None


def pyd_errors(e: ValidationError, labels: dict[str, str]) -> list[str]:
    out = []
    for er in e.errors():
        f = str(er["loc"][0]) if er["loc"] else ""
        out.append(f"{labels.get(f, f)}：{er['msg']}")
    return out


# ------------------------------------------------------------------ framework
@dataclass
class Column:
    header: str
    field: str
    required: bool = False
    note: str = ""
    aliases: tuple[str, ...] = ()


@dataclass
class Spec:
    type: str
    label: str
    perm: str
    columns: list[Column]
    sample: list[list]
    validate: Callable  # (ctx, rows, options) -> (clean, errors, summary)
    apply: Callable  # (ctx, clean, options) -> dict(created, updated, skipped, total_amount, ref_doc_no)
    options_help: dict = field(default_factory=dict)

    def header_map(self) -> dict[str, str]:
        m = {}
        for c in self.columns:
            m[c.header.rstrip("*")] = c.field
            for a in c.aliases:
                m[a] = c.field
        return m


def parse_sheet(spec: Spec, all_rows: list[tuple]) -> tuple[list[dict], list[int]]:
    if not all_rows:
        raise BizError("文件为空")
    hm = spec.header_map()
    header = [str(h).strip().rstrip("*") if h is not None else "" for h in all_rows[0]]
    fields = [hm.get(h) for h in header]
    missing = [c.header.rstrip("*") for c in spec.columns if c.required and c.field not in fields]
    if missing:
        raise BizError(f"表头缺少必填列：{'、'.join(missing)}。请使用导入模板")
    rows, row_map = [], []
    for n, r in enumerate(all_rows[1:], start=2):
        if r is None or all(blank(v) for v in r):
            continue
        rows.append({f: v for f, v in zip(fields, r) if f})
        row_map.append(n)
    if not rows:
        raise BizError("没有数据行")
    if len(rows) > MAX_ROWS:
        raise BizError(f"单次最多导入 {MAX_ROWS} 行")
    return rows, row_map


def lock_import(ctx: Ctx, import_type: str):
    ctx.db.execute(text("SELECT pg_advisory_xact_lock(:t, hashtext(:k))"), {"t": ctx.tenant_id, "k": "import:" + import_type})


def record_batch(ctx: Ctx, import_type: str, source: str | None, options: dict, rows: int, result: dict,
                 idem: str | None) -> ImportBatch:
    b = ImportBatch(tenant_id=ctx.tenant_id, doc_no=next_doc_no(ctx, "DR"), import_type=import_type, source=source,
                    options=options, row_count=rows, created_count=result.get("created", 0),
                    updated_count=result.get("updated", 0), skipped_count=result.get("skipped", 0),
                    total_amount=result.get("total_amount"), ref_doc_no=result.get("ref_doc_no"),
                    created_by=ctx.user.id, idempotency_key=idem)
    ctx.db.add(b)
    ctx.db.flush()
    return b


def run_import(ctx: Ctx, spec: Spec, rows: list[dict], options: dict, dry_run: bool, source: str | None,
               idem: str | None):
    """Returns dict(ok, errors, summary, preview?, batch?)."""
    if not dry_run:
        if idem and (b := ctx.db.execute(select(ImportBatch).where(ImportBatch.tenant_id == ctx.tenant_id,
                                                                  ImportBatch.idempotency_key == idem)).scalar_one_or_none()):
            return {"ok": True, "duplicate": True, "batch": b, "errors": [], "summary": {}}
        lock_import(ctx, spec.type)
    clean, errors, summary = spec.validate(ctx, rows, options)
    if errors or dry_run:
        return {"ok": not errors, "errors": errors, "summary": summary, "preview": [c["_preview"] for c in clean[:500]]}
    result = spec.apply(ctx, clean, options)
    batch = record_batch(ctx, spec.type, source, options, len(rows), result, idem)
    audit(ctx, "import", spec.type, batch.id,
          f"导入{spec.label}：新增 {result.get('created', 0)}，更新 {result.get('updated', 0)}，跳过 {result.get('skipped', 0)}"
          + (f"，金额 ¥{result['total_amount']}" if result.get("total_amount") is not None else ""),
          batch.doc_no, detail={"source": source, "ref": result.get("ref_doc_no")})
    return {"ok": True, "errors": [], "summary": summary, "batch": batch}


# ------------------------------------------------------------------ customers / suppliers
PARTY_LABELS = {"code": "编码", "name": "名称", "short_name": "简称", "contact_name": "联系人", "phone": "电话",
                "address": "地址", "delivery_address": "收货地址", "tax_no": "税号", "invoice_title": "开票抬头",
                "bank_name": "开户行", "bank_account": "银行账号", "payment_terms_days": "账期",
                "credit_limit": "信用额度", "license_no": "资质证照号", "license_expiry": "证照到期日", "remark": "备注"}
ON_EXISTING = {"error": "报错", "update": "更新已有（空白单元格不覆盖）", "skip": "跳过已有"}


def _party_validate(model, schema, is_customer: bool):
    def validate(ctx: Ctx, rows: list[dict], options: dict):
        mode = options.get("on_existing", "error")
        if mode not in ON_EXISTING:
            raise BizError("on_existing 参数无效")
        existing = {p.code: p for p in ctx.db.execute(select(model).where(model.tenant_id == ctx.tenant_id)).scalars()}
        users = {}
        if is_customer:
            for u in ctx.db.execute(select(User).where(User.tenant_id == ctx.tenant_id, User.is_active)).scalars():
                users[u.username] = u
                users.setdefault(u.display_name, u)
        clean, errors, seen = [], [], set()
        counts = {"create": 0, "update": 0, "skip": 0}
        for n, r in enumerate(rows, start=1):
            errs: list[str] = []
            data: dict[str, Any] = {}
            for k in ("code", "name", "short_name", "contact_name", "phone", "address", "delivery_address", "tax_no",
                      "invoice_title", "bank_name", "bank_account", "license_no", "remark"):
                if k in r and (v := to_str(r[k])) is not None:
                    data[k] = v
            if "payment_terms_days" in r and (v := to_int(r["payment_terms_days"], "账期", errs)) is not None:
                data["payment_terms_days"] = v
            if is_customer and "credit_limit" in r and (v := to_dec(r["credit_limit"], "信用额度", errs)) is not None:
                data["credit_limit"] = v
            if not is_customer and "license_expiry" in r and (v := to_date(r["license_expiry"], "证照到期日", errs)):
                data["license_expiry"] = v
            if is_customer and (sp := to_str(r.get("salesperson"))):
                if sp in users:
                    data["salesperson_id"] = users[sp].id
                else:
                    errs.append(f"业务员“{sp}”不存在（填写用户名或姓名）")
            code = data.get("code")
            if not code:
                errs.append("编码必填")
            elif code in seen:
                errs.append(f"文件内编码重复：{code}")
            seen.add(code)
            cur = existing.get(code) if code else None
            action = "create"
            if cur is not None:
                if mode == "error":
                    errs.append(f"编码 {code} 已存在（{cur.name}）。可选择“更新已有”或“跳过已有”")
                action = "update" if mode == "update" else "skip"
            if action == "create" and not data.get("name"):
                errs.append("名称必填")
            if not errs and action != "skip":
                merged = {c: getattr(cur, c) for c in schema.model_fields} if cur is not None else {}
                merged.update(data)
                try:
                    schema(**merged)
                except ValidationError as e:
                    errs.extend(pyd_errors(e, PARTY_LABELS))
            if errs:
                errors.append({"row": n, "messages": errs})
                continue
            counts[action] += 1
            clean.append({"action": action, "data": data, "obj": cur,
                          "_preview": {"action": {"create": "新增", "update": "更新", "skip": "跳过"}[action],
                                       **{k: (str(v) if isinstance(v, (Decimal, date)) else v) for k, v in data.items()}}})
        summary = {"rows": len(rows), "valid_rows": len(clean), "error_rows": len(errors), **counts}
        return clean, errors, summary
    return validate


def _party_apply(model, label: str):
    def apply(ctx: Ctx, clean: list[dict], options: dict):
        res = {"created": 0, "updated": 0, "skipped": 0}
        for c in clean:
            if c["action"] == "skip":
                res["skipped"] += 1
                continue
            if c["action"] == "create":
                obj = model(tenant_id=ctx.tenant_id, **c["data"])
                ctx.db.add(obj)
                res["created"] += 1
            else:
                obj = c["obj"]
                for k, v in c["data"].items():
                    setattr(obj, k, v)
                res["updated"] += 1
        ctx.db.flush()
        return res
    return apply


# ------------------------------------------------------------------ opening stock
def _stock_validate(ctx: Ctx, rows: list[dict], options: dict):
    default_date = biz_today()
    whs = {}
    for w in ctx.db.execute(select(Warehouse).where(Warehouse.tenant_id == ctx.tenant_id, Warehouse.is_active,
                                                    Warehouse.is_virtual.is_(False))).scalars():
        whs[w.code] = w
        whs.setdefault(w.name, w)
    prods = {p.code: p for p in ctx.db.execute(select(Product).where(Product.tenant_id == ctx.tenant_id)).scalars()}
    imported = set(ctx.db.execute(
        select(InventoryAdjustment.warehouse_id, InventoryAdjustmentLine.product_id, InventoryAdjustmentLine.batch_no)
        .join(InventoryAdjustment, InventoryAdjustment.id == InventoryAdjustmentLine.adjustment_id)
        .where(InventoryAdjustment.tenant_id == ctx.tenant_id, InventoryAdjustment.reason == "opening")).all())
    on_hand = {(w, p, b): q for w, p, b, q in ctx.db.execute(
        select(InventoryBalance.warehouse_id, InventoryBalance.product_id, InventoryBalance.batch_no, InventoryBalance.qty)
        .where(InventoryBalance.tenant_id == ctx.tenant_id, InventoryBalance.qty > 0)).all()}
    clean, errors, seen = [], [], set()
    for n, r in enumerate(rows, start=1):
        errs: list[str] = []
        wkey, pcode, batch = to_str(r.get("warehouse")), to_str(r.get("product_code")), to_str(r.get("batch_no")) or ""
        wh = whs.get(wkey) if wkey else None
        p = prods.get(pcode) if pcode else None
        if not wkey:
            errs.append("仓库必填")
        elif wh is None:
            errs.append(f"仓库“{wkey}”不存在（填写仓库编码或名称）")
        if not pcode:
            errs.append("商品编码必填")
        elif p is None:
            errs.append(f"商品编码 {pcode} 不存在")
        elif not p.is_active:
            errs.append(f"商品 {pcode} 已停用")
        elif (name := to_str(r.get("product_name"))) and name.replace(" ", "") != p.name.replace(" ", ""):
            errs.append(f"商品名称“{name}”与 {pcode} 的名称“{p.name}”不一致")
        if len(batch) > 60:
            errs.append("批号最长60字符")
        qty = to_dec(r.get("qty"), "数量", errs, 4)
        if qty is None and not any(e.startswith("数量") for e in errs):
            errs.append("数量必填")
        elif qty is not None and qty <= 0:
            errs.append("期初数量必须大于0")
        cost = to_dec(r.get("unit_cost"), "单位成本", errs, 4)
        amount = to_dec(r.get("amount"), "金额", errs, 2)
        if (cost is not None and cost < 0) or (amount is not None and amount < 0):
            errs.append("成本/金额不能为负")
        if qty and qty > 0 and not errs:
            if amount is None:
                cost = cost if cost is not None else (p.purchase_price if p else None)
                if cost is None:
                    errs.append("请填写单位成本或金额（商品也没有参考进价）")
                else:
                    amount = line_amount(qty, cost)
            elif cost is not None and abs(line_amount(qty, cost) - amount) > Decimal("0.01"):
                errs.append(f"金额 {amount} 与 数量×单位成本 = {line_amount(qty, cost)} 不一致")
        d = to_date(r.get("biz_date"), "入库日期", errs) or default_date
        if d > biz_today():
            errs.append("入库日期不能晚于今天")
        if wh and p:
            key = (wh.id, p.id, batch)
            if key in seen:
                errs.append(f"文件内重复：{wh.name} / {p.code} / 批号“{batch}”（同一仓库同一批号请合并为一行）")
            seen.add(key)
            if key in imported:
                errs.append("该仓库该商品该批号已导入过期初库存（如需更正请做库存调整）")
            elif key in on_hand:
                errs.append(f"该批次已有库存 {on_hand[key]}（已发生业务），请用库存调整而非期初导入")
        if errs:
            errors.append({"row": n, "messages": errs})
            continue
        clean.append({"wh": wh, "product": p, "batch": batch, "qty": q4(qty), "amount": money(amount), "date": d,
                      "_preview": {"warehouse": wh.name, "product_code": p.code, "product_name": p.name,
                                   "spec": p.spec, "unit": p.base_unit, "batch_no": batch, "qty": str(q4(qty)),
                                   "unit_cost": str((amount / qty).quantize(Decimal("0.0001"))),
                                   "amount": str(money(amount)), "biz_date": d.isoformat()}})
    total = sum((c["amount"] for c in clean), ZERO)
    summary = {"rows": len(rows), "valid_rows": len(clean), "error_rows": len(errors), "total_amount": str(money(total)),
               "warehouses": len({c["wh"].id for c in clean}), "products": len({c["product"].id for c in clean})}
    return clean, errors, summary


def _stock_apply(ctx: Ctx, clean: list[dict], options: dict):
    from app.services.adjustment import create_adjustment
    groups: dict[tuple, list] = {}
    for c in clean:
        groups.setdefault((c["wh"].id, c["date"]), []).append(c)
    docs, total = [], ZERO
    for (wh_id, d), lines in sorted(groups.items()):
        adj, _ = create_adjustment(ctx, AdjustmentIn(
            warehouse_id=wh_id, biz_date=d, reason="opening", remark=f"期初库存导入（{options.get('_source') or 'Excel'}）",
            lines=[{"product_id": c["product"].id, "batch_no": c["batch"], "qty": c["qty"], "amount": c["amount"]}
                   for c in lines]), None)
        docs.append(adj.doc_no)
        total += sum((c["amount"] for c in lines), ZERO)
    return {"created": len(clean), "total_amount": money(total), "ref_doc_no": "、".join(docs)[:200]}


# ------------------------------------------------------------------ opening bank / cash
ACCOUNT_TYPES = {"银行": "bank", "银行账户": "bank", "bank": "bank", "现金": "cash", "cash": "cash", "其他": "other", "other": "other"}


def account_has_payments(ctx: Ctx, account_id: int) -> bool:
    return bool(ctx.db.execute(select(func.count(Payment.id)).where(Payment.tenant_id == ctx.tenant_id,
                                                                     Payment.account_id == account_id)).scalar_one())


def _cash_validate(ctx: Ctx, rows: list[dict], options: dict):
    mode = options.get("on_existing", "error")
    existing = {a.name: a for a in ctx.db.execute(select(FinanceAccount).where(FinanceAccount.tenant_id == ctx.tenant_id)).scalars()}
    clean, errors, seen = [], [], set()
    for n, r in enumerate(rows, start=1):
        errs: list[str] = []
        name = to_str(r.get("name"))
        typ = ACCOUNT_TYPES.get(to_str(r.get("account_type")) or "银行")
        if typ is None:
            errs.append("类型应为 银行/现金/其他")
        bal = to_dec(r.get("opening_balance"), "期初余额", errs)
        if bal is None and not any(e.startswith("期初余额") for e in errs):
            errs.append("期初余额必填（无余额填0）")
        if not name:
            errs.append("账户名称必填")
        elif name in seen:
            errs.append(f"文件内账户名称重复：{name}")
        seen.add(name)
        cur = existing.get(name) if name else None
        action = "create"
        if cur is not None:
            if mode == "error":
                errs.append(f"账户“{name}”已存在。可选择“更新已有”")
            elif mode == "skip":
                action = "skip"
            else:
                action = "update"
                if bal is not None and bal != cur.opening_balance and account_has_payments(ctx, cur.id):
                    errs.append(f"账户“{name}”已有收付款记录，不能再修改期初余额")
        data = {"name": name, "account_type": typ, "opening_balance": bal,
                "bank_name": to_str(r.get("bank_name")), "account_no": to_str(r.get("account_no"))}
        if not errs and action != "skip":
            try:
                FinanceAccountIn(**{k: v for k, v in data.items() if v is not None})
            except ValidationError as e:
                errs.extend(pyd_errors(e, {"name": "账户名称", "opening_balance": "期初余额"}))
        if errs:
            errors.append({"row": n, "messages": errs})
            continue
        clean.append({"action": action, "data": data, "obj": cur,
                      "_preview": {"action": {"create": "新增", "update": "更新", "skip": "跳过"}[action], "name": name,
                                   "account_type": typ, "bank_name": data["bank_name"], "account_no": data["account_no"],
                                   "opening_balance": str(bal)}})
    total = sum((c["data"]["opening_balance"] for c in clean if c["action"] != "skip"), ZERO)
    summary = {"rows": len(rows), "valid_rows": len(clean), "error_rows": len(errors), "total_amount": str(money(total)),
               "create": sum(c["action"] == "create" for c in clean), "update": sum(c["action"] == "update" for c in clean),
               "skip": sum(c["action"] == "skip" for c in clean)}
    return clean, errors, summary


def _cash_apply(ctx: Ctx, clean: list[dict], options: dict):
    res = {"created": 0, "updated": 0, "skipped": 0}
    total = ZERO
    for c in clean:
        d = c["data"]
        if c["action"] == "skip":
            res["skipped"] += 1
            continue
        if c["action"] == "create":
            ctx.db.add(FinanceAccount(tenant_id=ctx.tenant_id, **{k: v for k, v in d.items() if v is not None}))
            res["created"] += 1
        else:
            a = ctx.db.execute(select(FinanceAccount).where(FinanceAccount.id == c["obj"].id).with_for_update()).scalar_one()
            if d["opening_balance"] != a.opening_balance and account_has_payments(ctx, a.id):
                raise BizError(f"账户“{a.name}”已有收付款记录，不能再修改期初余额", 409)
            for k, v in d.items():
                if v is not None:
                    setattr(a, k, v)
            res["updated"] += 1
        total += d["opening_balance"]
    ctx.db.flush()
    res["total_amount"] = money(total)
    return res


# ------------------------------------------------------------------ registry
def _cols(*cols) -> list[Column]:
    return [Column(*c) if isinstance(c, tuple) else c for c in cols]


COMMON_PARTY = [("联系人", "contact_name"), ("电话", "phone"), ("地址", "address")]
SPECS: dict[str, Spec] = {
    "customers": Spec(
        "customers", "客户", "customer:write",
        _cols(("客户编码*", "code", True, "唯一，如 KH001", ("编码",)), ("客户名称*", "name", False, "新增时必填", ("名称",)),
              ("简称", "short_name"), *COMMON_PARTY, ("收货地址", "delivery_address"), ("税号", "tax_no"),
              ("开票抬头", "invoice_title"), ("开户行", "bank_name"), ("银行账号", "bank_account"),
              ("账期(天)", "payment_terms_days", False, "默认30", ("账期",)), ("信用额度", "credit_limit", False, "0=不限"),
              ("业务员", "salesperson", False, "用户名或姓名"), ("备注", "remark")),
        [["KH101", "示例客户有限公司", "示例客户", "张三", "13800000000", "浙江省示例市", "浙江省示例市1号仓", "", "", "", "",
          30, 100000, "sales1", ""]],
        _party_validate(Customer, CustomerIn, True), _party_apply(Customer, "客户"), {"on_existing": ON_EXISTING}),
    "suppliers": Spec(
        "suppliers", "供应商", "supplier:write",
        _cols(("供应商编码*", "code", True, "唯一", ("编码",)), ("供应商名称*", "name", False, "新增时必填", ("名称",)),
              ("简称", "short_name"), *COMMON_PARTY, ("税号", "tax_no"), ("开户行", "bank_name"), ("银行账号", "bank_account"),
              ("账期(天)", "payment_terms_days", False, "默认30", ("账期",)), ("资质证照号", "license_no"),
              ("证照到期日", "license_expiry", False, "YYYY-MM-DD"), ("备注", "remark")),
        [["GYS101", "示例供应商有限公司", "示例供应商", "李四", "0512-60000000", "江苏省示例市", "", "", "", 45,
          "示例证照号", "2027-06-30", ""]],
        _party_validate(Supplier, SupplierIn, False), _party_apply(Supplier, "供应商"), {"on_existing": ON_EXISTING}),
    "opening_stock": Spec(
        "opening_stock", "期初库存", "inventory:adjust",
        _cols(("仓库*", "warehouse", True, "仓库编码或名称", ("仓库编码", "仓库名称")), ("商品编码*", "product_code", True),
              ("商品名称", "product_name", False, "可选，用于核对"), ("批号", "batch_no", False, "无批号留空"),
              ("数量*", "qty", True, "基本单位，最多4位小数", ("期初数量",)),
              ("单位成本", "unit_cost", False, "含税，与金额二选一", ("成本单价",)), ("金额", "amount", False, "库存总金额，优先于单位成本", ("库存金额",)),
              ("入库日期", "biz_date", False, "默认今天")),
        [["WH01", "HG-0001", "冰醋酸", "QC2611-01", 2000, 3.15, "", ""],
         ["WH01", "HG-0002", "甲醇", "", 1500, "", 3525.00, ""]],
        _stock_validate, _stock_apply),
    "opening_cash": Spec(
        "opening_cash", "期初资金账户", "account:write",
        _cols(("账户名称*", "name", True, "唯一，如 工行基本户"), ("类型", "account_type", False, "银行/现金/其他，默认银行"),
              ("开户行", "bank_name"), ("账号", "account_no"), ("期初余额*", "opening_balance", True, "启用日余额，可为0")),
        [["工行基本户", "银行", "示例银行", "6222000000000000", 500000], ["现金", "现金", "", "", 8000]],
        _cash_validate, _cash_apply, {"on_existing": ON_EXISTING}),
}
