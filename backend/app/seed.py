"""Seed a demo tenant with SYNTHETIC chemical-trading data. All companies and people are fictional.

Usage:  python -m app.seed            (skip if demo tenant exists)
        python -m app.seed --reset    (drop all tables, migrate, seed)
"""
import random
import sys
from datetime import timedelta
from decimal import Decimal

from sqlalchemy import select, text

from app.db import SessionLocal, engine
from app.deps import Ctx
from app.models import (Customer, FinanceAccount, Product, ProductCategory, ProductUnit, Supplier, Tenant, User,
                        Warehouse)
from app.numbers import biz_today
from app.permissions import permissions_for
from app.schemas.trade import (AdjustmentIn, FulfilLineIn, OrderLineIn, PurchaseOrderIn, ReceiptIn, ReturnIn,
                               ReturnLineIn, SalesOrderIn, ShipmentIn)
from app.security import hash_password
from app.services import adjustment, finance, purchase, sales

DEMO_PASSWORD = "demo1234"
USERS = [("admin", "系统管理员", "admin"), ("boss", "林总", "manager"), ("sales1", "王晓明", "sales"),
         ("sales2", "陈思雨", "sales"), ("buyer", "赵立军", "purchaser"), ("wh", "孙大伟", "warehouse"),
         ("fin", "周静", "finance")]
CATEGORIES = ["有机溶剂", "酸碱类", "无机盐", "树脂与助剂", "精细化学品"]
# code, name, alias, cas, cat, brand, grade, spec, purity, unit, pkg_unit, pkg_size, buy, sell, min_stock, hazardous
PRODUCTS = [
    ("HG-0001", "冰醋酸", "乙酸", "64-19-7", 0, "北辰石化", "工业级", "优等品", "≥99.8%", "kg", "桶", 25, "3.15", "3.80", 2000, True),
    ("HG-0002", "甲醇", "木醇", "67-56-1", 0, "海川化工", "工业级", "优等品", "≥99.9%", "kg", "桶", 160, "2.35", "2.85", 5000, True),
    ("HG-0003", "无水乙醇", "酒精", "64-17-5", 0, "江南化学", "工业级", "", "≥99.5%", "kg", "桶", 160, "6.40", "7.60", 1000, True),
    ("HG-0004", "丙酮", "二甲基酮", "67-64-1", 0, "北辰石化", "工业级", "", "≥99.5%", "kg", "桶", 160, "5.20", "6.30", 1000, True),
    ("HG-0005", "二氯甲烷", "DCM", "75-09-2", 0, "海川化工", "工业级", "", "≥99.9%", "kg", "桶", 270, "2.95", "3.55", 1500, False),
    ("HG-0006", "乙酸乙酯", "醋酸乙酯", "141-78-6", 0, "江南化学", "工业级", "", "≥99.7%", "kg", "桶", 180, "6.10", "7.20", 800, True),
    ("HG-0007", "甲苯", "", "108-88-3", 0, "北辰石化", "工业级", "", "≥99.5%", "kg", "桶", 170, "5.60", "6.50", 800, True),
    ("HG-0008", "异丙醇", "IPA", "67-63-0", 0, "海川化工", "电子级", "UP-S", "≥99.9%", "kg", "桶", 160, "8.90", "10.80", 500, True),
    ("HG-0101", "氢氧化钠", "片碱", "1310-73-2", 1, "东岳盐化", "工业级", "片状", "≥99%", "kg", "袋", 25, "3.40", "4.10", 3000, True),
    ("HG-0102", "盐酸", "", "7647-01-0", 1, "东岳盐化", "工业级", "31%", "31%", "kg", "吨桶", 1000, "0.38", "0.55", 5000, True),
    ("HG-0103", "硫酸", "", "7664-93-9", 1, "西岭化工", "工业级", "98%", "≥98%", "kg", "吨桶", 1000, "0.52", "0.72", 5000, True),
    ("HG-0104", "柠檬酸", "", "77-92-9", 1, "江南化学", "食品级", "一水", "≥99.5%", "kg", "袋", 25, "6.80", "8.20", 500, False),
    ("HG-0201", "碳酸钠", "纯碱", "497-19-8", 2, "东岳盐化", "工业级", "轻质", "≥99.2%", "kg", "袋", 40, "2.10", "2.55", 4000, False),
    ("HG-0202", "过氧化氢", "双氧水", "7722-84-1", 2, "西岭化工", "工业级", "27.5%", "27.5%", "kg", "桶", 30, "1.15", "1.60", 2000, True),
    ("HG-0203", "钛白粉", "二氧化钛", "13463-67-7", 2, "南岳钛业", "金红石型", "R-902", "≥93%", "kg", "袋", 25, "15.80", "18.50", 1000, False),
    ("HG-0301", "环氧树脂", "E-51", "25068-38-6", 3, "海川化工", "工业级", "E-51", "环氧值0.48-0.54", "kg", "桶", 220, "15.20", "17.90", 400, False),
    ("HG-0302", "聚乙二醇", "PEG-400", "25322-68-3", 3, "江南化学", "工业级", "PEG-400", "", "kg", "桶", 200, "10.50", "12.60", 300, False),
    ("HG-0303", "聚丙烯酰胺", "PAM", "9003-05-8", 3, "西岭化工", "工业级", "阴离子1200万", "≥90%", "kg", "袋", 25, "9.60", "11.80", 500, False),
    ("HG-0401", "三乙醇胺", "TEA", "102-71-6", 4, "北辰石化", "工业级", "85%", "≥85%", "kg", "桶", 230, "9.20", "10.90", 300, False),
    ("HG-0402", "N,N-二甲基甲酰胺", "DMF", "68-12-2", 4, "海川化工", "工业级", "", "≥99.9%", "kg", "桶", 190, "5.30", "6.25", 500, True),
    ("HG-0403", "乙二醇", "MEG", "107-21-1", 4, "北辰石化", "聚酯级", "", "≥99.8%", "kg", "桶", 230, "4.30", "5.05", 1000, False),
    ("HG-0404", "二甲基硅油", "硅油", "63148-62-9", 4, "南岳硅材", "工业级", "350cs", "", "kg", "桶", 200, "16.50", "19.80", 200, False),
]
SUPPLIERS = [("GYS001", "示例·北辰石化销售有限公司", "刘建国", 30, 400), ("GYS002", "示例·海川化工股份有限公司", "黄海", 45, 20),
             ("GYS003", "示例·江南化学品贸易有限公司", "吴婷", 30, 200), ("GYS004", "示例·东岳盐化集团有限公司", "郑强", 60, -5),
             ("GYS005", "示例·西岭化工有限公司", "钱伟", 30, 300), ("GYS006", "示例·南岳新材料有限公司", "冯涛", 30, 500)]
CUSTOMERS = [("KH001", "示例·星河涂料有限公司", "李华", 30, 300000), ("KH002", "示例·晨光电子材料有限公司", "张敏", 45, 500000),
             ("KH003", "示例·绿源水处理工程有限公司", "王磊", 30, 150000), ("KH004", "示例·华彩油墨有限公司", "刘洋", 60, 200000),
             ("KH005", "示例·恒信制药有限公司", "陈晨", 30, 0), ("KH006", "示例·瑞丰纺织印染有限公司", "杨帆", 30, 100000),
             ("KH007", "示例·立德胶粘剂有限公司", "赵磊", 45, 120000), ("KH008", "示例·宏远清洗剂厂", "孙丽", 15, 50000),
             ("KH009", "示例·安泰实验器材有限公司", "周杰", 30, 80000), ("KH010", "示例·明阳新能源材料有限公司", "吴迪", 60, 600000)]


def reset():
    with engine.begin() as c:
        c.execute(text("DROP SCHEMA public CASCADE; CREATE SCHEMA public;"))
    from alembic import command
    from alembic.config import Config
    import os
    base = os.path.dirname(os.path.dirname(__file__))
    cfg = Config(os.path.join(base, "alembic.ini"))
    cfg.set_main_option("script_location", os.path.join(base, "alembic"))
    command.upgrade(cfg, "head")


def seed():
    db = SessionLocal()
    if db.execute(select(Tenant).where(Tenant.code == "demo")).scalar_one_or_none():
        print("demo tenant already exists; use --reset to recreate")
        return
    rnd = random.Random(20261130)
    today = biz_today()
    t = Tenant(code="demo", name="示例化工贸易有限公司", settings={"over_delivery_tolerance": "0.05",
                                                                "low_margin_threshold": "0.05"})
    db.add(t)
    db.flush()
    users = {}
    for un, dn, role in USERS:
        users[un] = User(tenant_id=t.id, username=un, display_name=dn, role=role,
                         password_hash=hash_password(DEMO_PASSWORD), phone=f"1380000{rnd.randint(1000, 9999)}")
        db.add(users[un])
    cats = [ProductCategory(tenant_id=t.id, name=n, sort_order=i) for i, n in enumerate(CATEGORIES)]
    db.add_all(cats)
    whs = [Warehouse(tenant_id=t.id, code="WH01", name="苏州主仓", address="苏州市示例工业园区1号", keeper="孙大伟"),
           Warehouse(tenant_id=t.id, code="WH02", name="嘉兴危化品库", address="嘉兴市示例化工园区8号", keeper="何军")]
    db.add_all(whs)
    accts = [FinanceAccount(tenant_id=t.id, name="工行基本户", account_type="bank", bank_name="示例银行苏州分行",
                            account_no="6222000000001234", opening_balance=Decimal("800000")),
             FinanceAccount(tenant_id=t.id, name="现金", account_type="cash", opening_balance=Decimal("20000"))]
    db.add_all(accts)
    db.flush()
    prods = []
    for (code, name, alias, cas, ci, brand, grade, spec, purity, unit, pu, ps, buy, sell, mn, hz) in PRODUCTS:
        p = Product(tenant_id=t.id, code=code, name=name, alias=alias or None, cas_no=cas, category_id=cats[ci].id,
                    brand=brand, grade=grade, spec=spec or None, purity=purity or None, base_unit=unit,
                    package_unit=pu, package_size=Decimal(ps), purchase_price=Decimal(buy), sale_price=Decimal(sell),
                    min_stock=Decimal(mn) / 4, is_hazardous=hz, shelf_life_days=730)
        db.add(p)
        prods.append(p)
    db.flush()
    for p in prods:  # chemical trade is usually quoted per ton while stock is kept in kg
        if p.base_unit == "kg":
            db.add(ProductUnit(tenant_id=t.id, product_id=p.id, unit="吨", factor=Decimal("1000")))
    sups = []
    for code, name, contact, terms, lic_days in SUPPLIERS:
        s = Supplier(tenant_id=t.id, code=code, name=name, contact_name=contact, phone="0512-6000" + code[-3:],
                     payment_terms_days=terms, license_no=f"示例危化经字[2025]{code[-3:]}号",
                     license_expiry=today + timedelta(days=lic_days), address="江苏省示例市化工园区")
        db.add(s)
        sups.append(s)
    custs = []
    sales_users = [users["sales1"], users["sales2"]]
    db.flush()
    for i, (code, name, contact, terms, limit) in enumerate(CUSTOMERS):
        c = Customer(tenant_id=t.id, code=code, name=name, contact_name=contact, phone=f"139{rnd.randint(10000000, 99999999)}",
                     address="浙江省示例市经济开发区", delivery_address=f"浙江省示例市经济开发区{i + 1}号厂区仓库",
                     tax_no=f"91330000MA2{rnd.randint(1000000, 9999999)}X", invoice_title=name.replace("示例·", ""),
                     payment_terms_days=terms, credit_limit=Decimal(limit), salesperson_id=sales_users[i % 2].id)
        db.add(c)
        custs.append(c)
    db.commit()

    admin = Ctx(db=db, user=users["admin"], perms=permissions_for("admin"))
    D = lambda x: Decimal(str(x))  # noqa: E731

    def as_user(u):
        return Ctx(db=db, user=users[u], perms=permissions_for(users[u].role))

    start = today - timedelta(days=75)
    # opening stock for a subset of products
    adjustment.create_adjustment(admin, AdjustmentIn(warehouse_id=whs[0].id, biz_date=start, reason="opening",
                                                     remark="期初库存导入", lines=[
        {"product_id": p.id, "batch_no": f"QC{start:%Y%m}-{i:02d}", "qty": D(rnd.choice([4000, 6000, 8000, 10000])),
         "unit_cost": p.purchase_price} for i, p in enumerate(prods[:18])]), None)
    db.commit()

    sup_of = {"北辰石化": 0, "海川化工": 1, "江南化学": 2, "东岳盐化": 3, "西岭化工": 4, "南岳钛业": 5, "南岳硅材": 5}
    # purchases
    for k in range(14):
        d = start + timedelta(days=3 + k * 5)
        d = min(d, today - timedelta(days=2))
        p_list = rnd.sample(prods, rnd.randint(1, 3))
        sup = sups[sup_of[p_list[0].brand]]
        lines = [OrderLineIn(product_id=p.id, qty=D(rnd.choice([3000, 5000, 8000, 10000])),
                             unit_price=(p.purchase_price * D(rnd.choice(["0.97", "1.00", "1.02", "1.04"]))).quantize(D("0.01")))
                 for p in p_list]
        po, _ = purchase.create_order(as_user("buyer"), PurchaseOrderIn(supplier_id=sup.id, order_date=d, lines=lines,
                                                                        expected_date=d + timedelta(days=5)), None)
        db.commit()
        if k == 13:
            continue  # leave as draft
        purchase.transition(as_user("boss"), po.id, "approve")
        db.commit()
        if k >= 11:
            continue  # approved, in transit
        wh = whs[1] if p_list[0].is_hazardous and rnd.random() < 0.4 else whs[0]
        partial = k in (4, 9)
        rlines = [FulfilLineIn(order_line_id=l.id, qty=(l.qty * D("0.5") if partial else l.qty),
                               batch_no=f"{d:%y%m%d}{rnd.randint(10, 99)}") for l in po.lines]
        purchase.receive(as_user("wh"), po.id, ReceiptIn(warehouse_id=wh.id, biz_date=d + timedelta(days=2),
                                                         lines=rlines), None)
        db.commit()
    # supplier payments
    for s in sups[:4]:
        bal = finance.party_balance(admin, "AP", s.id)["balance"]
        if bal > 0:
            finance.create_payment(as_user("fin"), kind="payment", party_id=s.id, account_id=accts[0].id,
                                   biz_date=today - timedelta(days=rnd.randint(3, 20)),
                                   amount=(bal * D("0.6")).quantize(D("0.01")), method="银行转账", reference=None,
                                   remark="货款", allocations=None, auto_allocate=True, idem_key=None)
            db.commit()
    # sales
    shipped_orders = []
    for k in range(30):
        d = today - timedelta(days=(29 - k) * 2)
        cust = custs[k % len(custs)]
        p_list = rnd.sample(prods[:16], rnd.randint(1, 3))
        lines = [OrderLineIn(product_id=p.id, qty=D(rnd.choice([200, 500, 1000, 1500])),
                             unit_price=(p.sale_price * D(rnd.choice(["0.96", "1.00", "1.03", "1.05"]))).quantize(D("0.01")))
                 for p in p_list]
        seller = "sales1" if cust.salesperson_id == users["sales1"].id else "sales2"
        so, _ = sales.create_order(as_user(seller), SalesOrderIn(customer_id=cust.id, order_date=d, lines=lines,
                                                                 delivery_date=d + timedelta(days=3)), None)
        db.commit()
        if k in (27, 29):
            continue  # drafts awaiting approval
        try:
            sales.transition(as_user("boss"), so.id, "approve")
            db.commit()
        except Exception:
            db.rollback()
            continue
        if k in (20, 25, 28):
            continue  # approved, waiting for shipment
        partial = k in (6, 15, 22)
        try:
            sh, _ = sales.ship(as_user("wh"), so.id, ShipmentIn(
                warehouse_id=whs[0].id, biz_date=min(d + timedelta(days=1), today), carrier="示例物流", vehicle_no="苏E·D" + str(rnd.randint(10000, 99999)),
                driver="师傅" + str(k), lines=[FulfilLineIn(order_line_id=l.id, qty=(l.qty * D("0.6") if partial else l.qty))
                                             for l in so.lines]), None)
            db.commit()
            shipped_orders.append((so, sh))
        except Exception:
            db.rollback()
    # customer receipts (some fully, some partially, some unpaid -> overdue)
    for c in custs:
        bal = finance.party_balance(admin, "AR", c.id)["balance"]
        if bal <= 0:
            continue
        ratio = D(rnd.choice(["0", "0.5", "0.8", "1"]))
        amt = (bal * ratio).quantize(D("0.01"))
        if amt > 0:
            finance.create_payment(as_user("fin"), kind="receipt", party_id=c.id, account_id=accts[0].id,
                                   biz_date=today - timedelta(days=rnd.randint(1, 15)), amount=amt,
                                   method=rnd.choice(["银行转账", "银行承兑汇票"]), reference=None, remark="货款",
                                   allocations=None, auto_allocate=True, idem_key=None)
            db.commit()
    # one sales return and one purchase return
    if shipped_orders:
        so, sh = shipped_orders[2]
        sales.return_goods(as_user("wh"), sh.id, ReturnIn(biz_date=today - timedelta(days=5), reason="包装破损",
                                                          lines=[ReturnLineIn(source_line_id=sh.lines[0].id,
                                                                              qty=min(sh.lines[0].qty, D(50)))]), None)
        db.commit()
    from app.models import PurchaseReceipt
    rc = db.execute(select(PurchaseReceipt).where(PurchaseReceipt.tenant_id == t.id).order_by(PurchaseReceipt.id)).scalars().first()
    if rc:
        try:
            purchase.return_goods(as_user("wh"), rc.id, ReturnIn(biz_date=today - timedelta(days=8), reason="含量不达标",
                                                                 lines=[ReturnLineIn(source_line_id=rc.lines[0].id, qty=D(100))]), None)
            db.commit()
        except Exception:
            db.rollback()
    from app.seed_v03 import seed_v03
    seed_v03(db, t, users, prods, sups, custs, whs, accts, shipped_orders)
    db.close()
    print(f"Seeded demo tenant. Login: 企业编码 demo / 用户 admin / 密码 {DEMO_PASSWORD}")


if __name__ == "__main__":
    if "--reset" in sys.argv:
        reset()
    seed()
