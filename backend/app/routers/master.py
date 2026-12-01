import io
from decimal import Decimal, InvalidOperation

from fastapi import APIRouter, Depends, File, HTTPException, UploadFile
from openpyxl import load_workbook
from pydantic import BaseModel, ValidationError
from sqlalchemy import func, or_, select

from app.deps import Ctx, get_ctx, require
from app.models import (Customer, FinanceAccount, InventoryBalance, Product, ProductCategory, ProductUnit, PurchaseOrder,
                        PurchaseOrderLine, SalesOrder, SalesOrderLine, Supplier, User, Warehouse)
from app.permissions import ROLE_LABELS, ROLE_PERMISSIONS
from app.routers.util import commit_or_conflict, paginate, xlsx_response
from app.schemas.master import (CategoryIn, CustomerIn, FinanceAccountIn, ProductIn, SupplierIn, UserIn,
                                WarehouseIn)
from app.security import hash_password
from app.serialize import row, ser
from app.services.common import BizError, audit, get_owned
from app.services.finance import party_balance
from app.services.units import unit_options

router = APIRouter(prefix="/api", tags=["master"])

PRODUCT_COST_FIELDS = {"purchase_price"}


def _validate_refs(ctx: Ctx, data: BaseModel):
    if getattr(data, "category_id", None):
        get_owned(ctx, ProductCategory, data.category_id, "商品分类")
    if getattr(data, "parent_id", None):
        get_owned(ctx, ProductCategory, data.parent_id, "上级分类")
    if getattr(data, "salesperson_id", None):
        get_owned(ctx, User, data.salesperson_id, "业务员")
    if getattr(data, "supplier_id", None):
        get_owned(ctx, Supplier, data.supplier_id, "供应商")
    if getattr(data, "provider_id", None):
        from app.models import LogisticsProvider
        get_owned(ctx, LogisticsProvider, data.provider_id, "物流商")


def make_crud(path: str, model, schema: type[BaseModel], label: str, write_perm: str, search_cols: list,
              enrich=None, hide_without_cost: set[str] = frozenset(), export_cols: list[tuple[str, str]] | None = None,
              default_sort=None, before_update=None):
    def _out(ctx: Ctx, objs):
        excl = set() if ctx.can("cost:view") else set(hide_without_cost)
        items = [row(o, exclude=excl) for o in objs]
        if enrich:
            enrich(ctx, items)
        return items

    def _query(ctx: Ctx, q: str | None, active: bool | None, include_virtual: bool = False):
        stmt = select(model).where(model.tenant_id == ctx.tenant_id)
        if hasattr(model, "is_virtual") and not include_virtual:
            stmt = stmt.where(model.is_virtual.is_(False))  # system warehouse for direct shipments
        if q:
            like = f"%{q.strip()}%"
            stmt = stmt.where(or_(*[c.ilike(like) for c in search_cols]))
        if active is not None and hasattr(model, "is_active"):
            stmt = stmt.where(model.is_active == active)
        return stmt

    @router.get(path, name=f"list_{path}")
    def list_items(q: str | None = None, active: bool | None = None, page: int = 1, page_size: int = 20,
                   sort: str | None = None, order: str = "asc", include_virtual: bool = False,
                   ctx: Ctx = Depends(require("master:read"))):
        rows, total = paginate(ctx, _query(ctx, q, active, include_virtual), page, page_size, model, sort, order,
                               default_sort or [model.id.desc()])
        return {"items": _out(ctx, [r[0] for r in rows]), "total": total}

    if export_cols:
        @router.get(path + "/export", name=f"export_{path}")
        def export(q: str | None = None, active: bool | None = None, ctx: Ctx = Depends(require("master:read"))):
            objs = ctx.db.execute(_query(ctx, q, active).order_by(model.id)).scalars().all()
            items = _out(ctx, objs)
            cols = [(k, h) for k, h in export_cols if not (k in hide_without_cost and not ctx.can("cost:view"))]
            return xlsx_response(f"{label}.xlsx", [h for _, h in cols], [[it.get(k) for k, _ in cols] for it in items])

    @router.get(path + "/{obj_id}", name=f"get_{path}")
    def get_item(obj_id: int, ctx: Ctx = Depends(require("master:read"))):
        return _out(ctx, [get_owned(ctx, model, obj_id, label)])[0]

    @router.post(path, name=f"create_{path}", status_code=201)
    def create_item(data: schema, ctx: Ctx = Depends(require(write_perm))):  # type: ignore[valid-type]
        _validate_refs(ctx, data)
        obj = model(tenant_id=ctx.tenant_id, **data.model_dump())
        ctx.db.add(obj)
        ctx.db.flush()
        audit(ctx, "create", model.__tablename__, obj.id, f"新建{label}：{getattr(obj, 'name', '')}")
        commit_or_conflict(ctx)
        return _out(ctx, [obj])[0]

    @router.put(path + "/{obj_id}", name=f"update_{path}")
    def update_item(obj_id: int, data: schema, ctx: Ctx = Depends(require(write_perm))):  # type: ignore[valid-type]
        obj = get_owned(ctx, model, obj_id, label, lock=True)
        _validate_refs(ctx, data)
        payload = data.model_dump()
        if not ctx.can("cost:view"):
            for k in hide_without_cost:
                payload.pop(k, None)
        if before_update:
            before_update(ctx, obj, payload)
        changes = {k: [ser(getattr(obj, k)), ser(v)] for k, v in payload.items() if getattr(obj, k) != v}
        for k, v in payload.items():
            setattr(obj, k, v)
        if changes:
            audit(ctx, "update", model.__tablename__, obj.id, f"修改{label}：{getattr(obj, 'name', '')}",
                  detail=changes)
        commit_or_conflict(ctx)
        return _out(ctx, [obj])[0]

    return list_items


# --- enrichers ---------------------------------------------------------------------------
def _enrich_products(ctx: Ctx, items: list[dict]):
    ids = [i["id"] for i in items]
    if not ids:
        return
    stock = dict(ctx.db.execute(
        select(InventoryBalance.product_id, func.sum(InventoryBalance.qty))
        .where(InventoryBalance.tenant_id == ctx.tenant_id, InventoryBalance.product_id.in_(ids))
        .group_by(InventoryBalance.product_id)).all())
    cats = dict(ctx.db.execute(select(ProductCategory.id, ProductCategory.name)
                               .where(ProductCategory.tenant_id == ctx.tenant_id)).all())
    extra: dict[int, list] = {}
    for u in ctx.db.execute(select(ProductUnit).where(ProductUnit.tenant_id == ctx.tenant_id,
                                                      ProductUnit.product_id.in_(ids)).order_by(ProductUnit.factor)).scalars():
        extra.setdefault(u.product_id, []).append(u)
    prods = {p.id: p for p in ctx.db.execute(select(Product).where(Product.id.in_(ids))).scalars()}
    for i in items:
        i["stock_qty"] = ser(stock.get(i["id"], Decimal("0")))
        i["category_name"] = cats.get(i.get("category_id"))
        i["units"] = ser(unit_options(ctx, prods[i["id"]], extra.get(i["id"], [])))


def _enrich_customers(ctx: Ctx, items: list[dict]):
    users = dict(ctx.db.execute(select(User.id, User.display_name).where(User.tenant_id == ctx.tenant_id)).all())
    for i in items:
        i["salesperson_name"] = users.get(i.get("salesperson_id"))
        if ctx.can("finance:read") or ctx.can("sales:price"):
            i["receivable"] = ser(party_balance(ctx, "AR", i["id"])["balance"])


def _enrich_suppliers(ctx: Ctx, items: list[dict]):
    if ctx.can("finance:read") or ctx.can("purchase:read"):
        for i in items:
            i["payable"] = ser(party_balance(ctx, "AP", i["id"])["balance"])


def _enrich_accounts(ctx: Ctx, items: list[dict]):
    from app.models import Payment
    for i in items:
        rec, pay = ctx.db.execute(
            select(func.coalesce(func.sum(Payment.amount).filter(Payment.kind == "receipt"), 0),
                   func.coalesce(func.sum(Payment.amount).filter(Payment.kind == "payment"), 0))
            .where(Payment.tenant_id == ctx.tenant_id, Payment.account_id == i["id"], Payment.voided_at.is_(None))).one()
        i["balance"] = ser(Decimal(i["opening_balance"]) + rec - pay)


def _guard_opening_balance(ctx: Ctx, acct, payload: dict):
    from app.services.imports import account_has_payments
    if payload.get("opening_balance") is not None and payload["opening_balance"] != acct.opening_balance \
            and account_has_payments(ctx, acct.id):
        raise BizError("该账户已有收付款记录，期初余额不能再修改", 409)


make_crud("/product-categories", ProductCategory, CategoryIn, "商品分类", "product:write", [ProductCategory.name],
          default_sort=[ProductCategory.sort_order, ProductCategory.id])
make_crud("/products", Product, ProductIn, "商品", "product:write",
          [Product.code, Product.name, Product.alias, Product.cas_no, Product.brand, Product.spec],
          enrich=_enrich_products, hide_without_cost=PRODUCT_COST_FIELDS,
          export_cols=[("code", "商品编码"), ("name", "商品名称"), ("alias", "别名"), ("cas_no", "CAS号"),
                       ("category_name", "分类"), ("brand", "品牌/厂家"), ("grade", "等级"), ("spec", "规格"),
                       ("purity", "含量"), ("base_unit", "基本单位"), ("package_unit", "包装单位"),
                       ("package_size", "每包装数量"), ("purchase_price", "参考进价"), ("sale_price", "参考售价"),
                       ("min_stock", "最低库存"), ("stock_qty", "当前库存")])
make_crud("/customers", Customer, CustomerIn, "客户", "customer:write",
          [Customer.code, Customer.name, Customer.short_name, Customer.contact_name, Customer.phone],
          enrich=_enrich_customers,
          export_cols=[("code", "客户编码"), ("name", "客户名称"), ("contact_name", "联系人"), ("phone", "电话"),
                       ("address", "地址"), ("tax_no", "税号"), ("payment_terms_days", "账期(天)"),
                       ("credit_limit", "信用额度"), ("salesperson_name", "业务员"), ("receivable", "应收余额")])
make_crud("/suppliers", Supplier, SupplierIn, "供应商", "supplier:write",
          [Supplier.code, Supplier.name, Supplier.short_name, Supplier.contact_name, Supplier.phone],
          enrich=_enrich_suppliers,
          export_cols=[("code", "供应商编码"), ("name", "供应商名称"), ("contact_name", "联系人"), ("phone", "电话"),
                       ("address", "地址"), ("payment_terms_days", "账期(天)"), ("license_no", "许可证号"),
                       ("license_expiry", "许可证到期"), ("payable", "应付余额")])
make_crud("/warehouses", Warehouse, WarehouseIn, "仓库", "warehouse:write", [Warehouse.code, Warehouse.name],
          default_sort=[Warehouse.code, Warehouse.id])
make_crud("/finance-accounts", FinanceAccount, FinanceAccountIn, "资金账户", "account:write",
          [FinanceAccount.name, FinanceAccount.account_no], enrich=_enrich_accounts, before_update=_guard_opening_balance,
          default_sort=[FinanceAccount.id])


# --- product import ----------------------------------------------------------------------
IMPORT_MAP = {"商品编码": "code", "商品名称": "name", "别名": "alias", "CAS号": "cas_no", "品牌/厂家": "brand",
              "等级": "grade", "规格": "spec", "含量": "purity", "基本单位": "base_unit", "包装单位": "package_unit",
              "每包装数量": "package_size", "参考进价": "purchase_price", "参考售价": "sale_price",
              "最低库存": "min_stock"}


@router.post("/products/import")
async def import_products(file: UploadFile = File(...), ctx: Ctx = Depends(require("product:write"))):
    content = await file.read()
    if len(content) > 5 * 1024 * 1024:
        raise HTTPException(400, "文件过大（最大 5MB）")
    try:
        ws = load_workbook(io.BytesIO(content), read_only=True, data_only=True).active
    except Exception:
        raise HTTPException(400, "无法读取Excel文件")
    rows = list(ws.iter_rows(values_only=True))
    if not rows:
        raise HTTPException(400, "文件为空")
    header = [str(h).strip() if h else "" for h in rows[0]]
    if "商品编码" not in header or "商品名称" not in header:
        raise HTTPException(400, "表头需包含：商品编码、商品名称")
    errors, created, updated = [], 0, 0
    for n, r in enumerate(rows[1:], start=2):
        raw = {IMPORT_MAP[h]: v for h, v in zip(header, r) if h in IMPORT_MAP and v not in (None, "")}
        if not raw:
            continue
        for k in ("package_size", "purchase_price", "sale_price", "min_stock"):
            if k in raw:
                try:
                    raw[k] = Decimal(str(raw[k]))
                except InvalidOperation:
                    errors.append(f"第{n}行：{k} 不是有效数字")
        raw = {k: (str(v).strip() if isinstance(v, (str, int)) and k not in ("package_size",) else v)
               for k, v in raw.items()}
        try:
            data = ProductIn(**raw)
        except ValidationError as e:
            errors.append(f"第{n}行：{e.errors()[0]['loc'][0]} {e.errors()[0]['msg']}")
            continue
        existing = ctx.db.execute(select(Product).where(Product.tenant_id == ctx.tenant_id,
                                                        Product.code == data.code)).scalar_one_or_none()
        fields = data.model_dump(exclude_unset=True)
        if existing:
            for k, v in fields.items():
                setattr(existing, k, v)
            updated += 1
        else:
            ctx.db.add(Product(tenant_id=ctx.tenant_id, **data.model_dump()))
            created += 1
    if errors:
        ctx.db.rollback()
        return {"ok": False, "errors": errors[:50]}
    audit(ctx, "import", "products", None, f"导入商品：新增 {created}，更新 {updated}")
    commit_or_conflict(ctx)
    return {"ok": True, "created": created, "updated": updated}


# --- users -------------------------------------------------------------------------------
@router.get("/users")
def list_users(ctx: Ctx = Depends(get_ctx)):
    users = ctx.db.execute(select(User).where(User.tenant_id == ctx.tenant_id).order_by(User.id)).scalars().all()
    full = ctx.can("user:manage")
    return {"items": [
        row(u) if full else {"id": u.id, "display_name": u.display_name, "role": u.role} for u in users
    ], "roles": [{"value": k, "label": v} for k, v in ROLE_LABELS.items()]}


@router.post("/users", status_code=201)
def create_user(data: UserIn, ctx: Ctx = Depends(require("user:manage"))):
    if data.role not in ROLE_PERMISSIONS:
        raise BizError("角色无效")
    if not data.password:
        raise BizError("请设置初始密码")
    u = User(tenant_id=ctx.tenant_id, username=data.username, display_name=data.display_name, role=data.role,
             phone=data.phone, is_active=data.is_active, password_hash=hash_password(data.password))
    ctx.db.add(u)
    ctx.db.flush()
    audit(ctx, "create", "users", u.id, f"新建用户 {u.username}（{ROLE_LABELS[u.role]}）")
    commit_or_conflict(ctx, "用户名已存在")
    return row(u)


@router.put("/users/{user_id}")
def update_user(user_id: int, data: UserIn, ctx: Ctx = Depends(require("user:manage"))):
    u = get_owned(ctx, User, user_id, "用户", lock=True)
    if data.role not in ROLE_PERMISSIONS:
        raise BizError("角色无效")
    if u.id == ctx.user.id and (not data.is_active or data.role != "admin"):
        raise BizError("不能停用自己或修改自己的管理员角色")
    u.display_name, u.role, u.phone, u.is_active = data.display_name, data.role, data.phone, data.is_active
    if data.password:
        u.password_hash = hash_password(data.password)
    audit(ctx, "update", "users", u.id, f"修改用户 {u.username}")
    commit_or_conflict(ctx)
    return row(u)


# --- price history -----------------------------------------------------------------------
@router.get("/price-history")
def price_history(product_id: int, customer_id: int | None = None, supplier_id: int | None = None,
                  ctx: Ctx = Depends(get_ctx)):
    """Historical transaction prices (from approved orders) for fast quoting."""
    get_owned(ctx, Product, product_id, "商品")
    out = {}
    if ctx.can("sales:price"):
        stmt = (select(SalesOrder.doc_no, SalesOrder.order_date, Customer.name, SalesOrderLine.unit_qty,
                       SalesOrderLine.entry_price, SalesOrderLine.unit)
                .join(SalesOrder, SalesOrder.id == SalesOrderLine.order_id)
                .join(Customer, Customer.id == SalesOrder.customer_id)
                .where(SalesOrder.tenant_id == ctx.tenant_id, SalesOrderLine.product_id == product_id,
                       SalesOrder.status.notin_(("draft", "cancelled")))
                .order_by(SalesOrder.order_date.desc(), SalesOrder.id.desc()).limit(10))
        if customer_id:
            stmt = stmt.where(SalesOrder.customer_id == customer_id)
        out["sales"] = [dict(zip(("doc_no", "date", "partner", "qty", "unit_price", "unit"), ser(list(r))))
                        for r in ctx.db.execute(stmt).all()]
    if ctx.can("cost:view") and ctx.can("purchase:read"):
        stmt = (select(PurchaseOrder.doc_no, PurchaseOrder.order_date, Supplier.name, PurchaseOrderLine.unit_qty,
                       PurchaseOrderLine.entry_price, PurchaseOrderLine.unit)
                .join(PurchaseOrder, PurchaseOrder.id == PurchaseOrderLine.order_id)
                .join(Supplier, Supplier.id == PurchaseOrder.supplier_id)
                .where(PurchaseOrder.tenant_id == ctx.tenant_id, PurchaseOrderLine.product_id == product_id,
                       PurchaseOrder.status.notin_(("draft", "cancelled")))
                .order_by(PurchaseOrder.order_date.desc(), PurchaseOrder.id.desc()).limit(10))
        if supplier_id:
            stmt = stmt.where(PurchaseOrder.supplier_id == supplier_id)
        out["purchase"] = [dict(zip(("doc_no", "date", "partner", "qty", "unit_price", "unit"), ser(list(r))))
                           for r in ctx.db.execute(stmt).all()]
    return out


# --- product units -----------------------------------------------------------------------
class UnitIn(BaseModel):
    unit: str
    factor: Decimal


class UnitsIn(BaseModel):
    units: list[UnitIn]


@router.get("/products/{product_id}/units")
def get_units(product_id: int, ctx: Ctx = Depends(require("master:read"))):
    p = get_owned(ctx, Product, product_id, "商品")
    return {"items": ser(unit_options(ctx, p))}


@router.put("/products/{product_id}/units")
def set_units(product_id: int, data: UnitsIn, ctx: Ctx = Depends(require("product:write"))):
    """Replace the product's extra units. Existing order lines keep their own factor snapshot."""
    from sqlalchemy import delete
    p = get_owned(ctx, Product, product_id, "商品", lock=True)
    seen = {p.base_unit}
    if p.package_unit:
        seen.add(p.package_unit)
    rows = []
    for u in data.units:
        name = u.unit.strip()
        if not name or len(name) > 20:
            raise BizError("单位名称不能为空且不超过20字")
        if name in seen:
            raise BizError(f"单位“{name}”重复（基本单位、包装单位已自动包含）")
        if not (Decimal(0) < u.factor < Decimal("1e9")) or u.factor != u.factor.quantize(Decimal("0.000001")):
            raise BizError(f"单位“{name}”的换算系数无效（大于0，最多6位小数）")
        seen.add(name)
        rows.append(ProductUnit(tenant_id=ctx.tenant_id, product_id=p.id, unit=name, factor=u.factor))
    ctx.db.execute(delete(ProductUnit).where(ProductUnit.product_id == p.id, ProductUnit.tenant_id == ctx.tenant_id))
    ctx.db.add_all(rows)
    audit(ctx, "update", "product_units", p.id, f"设置商品单位：{p.name} " + "，".join(f"1{r.unit}={r.factor.normalize()}{p.base_unit}" for r in rows))
    commit_or_conflict(ctx)
    return {"items": ser(unit_options(ctx, p))}


# --- logistics master data ----------------------------------------------------------------
from app.models import Driver, LogisticsProvider, Vehicle  # noqa: E402
from app.schemas.master import DriverIn, LogisticsProviderIn, VehicleIn  # noqa: E402


def _enrich_logi(ctx: Ctx, items: list[dict]):
    names = dict(ctx.db.execute(select(LogisticsProvider.id, LogisticsProvider.name)
                                .where(LogisticsProvider.tenant_id == ctx.tenant_id)).all())
    for i in items:
        if "provider_id" in i:
            i["provider_name"] = names.get(i["provider_id"])


make_crud("/logistics-providers", LogisticsProvider, LogisticsProviderIn, "物流商", "logistics:write",
          [LogisticsProvider.name, LogisticsProvider.contact_name], default_sort=[LogisticsProvider.name])
make_crud("/vehicles", Vehicle, VehicleIn, "车辆", "logistics:write", [Vehicle.plate_no, Vehicle.vehicle_type],
          enrich=_enrich_logi, default_sort=[Vehicle.plate_no])
make_crud("/drivers", Driver, DriverIn, "司机", "logistics:write", [Driver.name, Driver.phone],
          enrich=_enrich_logi, default_sort=[Driver.name])
