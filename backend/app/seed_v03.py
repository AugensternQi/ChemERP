"""V0.3 demo data: logistics, quality documents, qualifications, complaints, quotations, contracts, reservations,
transfers, counts, late freight, customer freight, sales-linked and direct purchasing. SYNTHETIC data only."""
import io
from datetime import datetime, timedelta, timezone
from decimal import Decimal as D

from sqlalchemy import select

from app.deps import Ctx
from app.models import (InventoryBatch, PurchaseReceipt, SalesOrder, SalesShipment, SalesShipmentLine, Supplier, Tenant)
from app.numbers import biz_today
from app.permissions import permissions_for
from app.schemas.commercial import ContractIn, ConvertIn, DocLineIn, InquiryIn, QuotationIn, StatusIn, SupplierQuoteIn, SupplierQuoteLineIn
from app.schemas.inventory import CountIn, ReservationIn, TransferIn, TransferLineIn
from app.schemas.logistics import DeliveryIn, SignedLineIn, SignIn
from app.schemas.quality import ComplaintIn, ComplaintUpdateIn, QualificationIn, QualityDocIn
from app.schemas.trade import (ChargeIn, CostAdjustIn, CustomerChargeIn, DirectShipIn, DirectShipLineIn, FulfilLineIn,
                               LinkedPOIn, LinkedPOLineIn, OrderLineIn, ReceiptIn, SalesOrderIn, ShipmentIn)
from app.services import (attachments, commercial, cost_adjust, logistics, procurement, purchase, quality, sales, stock)


def _pdf(title: str, lines: list[str]) -> bytes:
    from reportlab.lib.pagesizes import A4
    from reportlab.pdfgen import canvas
    from app.services.pdf import FONT
    buf = io.BytesIO()
    c = canvas.Canvas(buf, pagesize=A4)
    c.setFont(FONT, 16)
    c.drawString(60, 780, title)
    c.setFont(FONT, 10)
    c.drawString(60, 760, "【演示用合成文件，非真实安全数据，请勿用于实际作业】")
    y = 730
    for ln in lines:
        c.drawString(60, y, ln)
        y -= 18
    c.save()
    return buf.getvalue()


def seed_v03(db, t: Tenant, users: dict, prods: list, sups: list, custs: list, whs: list, accts: list, shipped: list):
    today = biz_today()
    ctx = lambda u: Ctx(db=db, user=users[u], perms=permissions_for(users[u].role))  # noqa: E731
    admin, boss, wh, buyer, s1, fin = ctx("admin"), ctx("boss"), ctx("wh"), ctx("buyer"), ctx("sales1"), ctx("fin")
    t.settings = {**(t.settings or {}), "company": {"address": "江苏省苏州市示例工业园区1号", "phone": "0512-60000000",
                                                    "tax_no": "91320500MA1EXAMPLE", "bank": "示例银行苏州分行 6222000000001234"},
                  "settle_under_tolerance": "0.02"}
    db.commit()

    # ------------------------------------------------ logistics
    from app.models import Driver, LogisticsProvider, Vehicle
    carrier = Supplier(tenant_id=t.id, code="WL001", name="示例·安达危货运输有限公司", contact_name="马俊", phone="0512-61110001",
                       payment_terms_days=30, address="苏州市示例物流园")
    db.add(carrier)
    db.flush()
    p1 = LogisticsProvider(tenant_id=t.id, name="示例·安达危货运输", supplier_id=carrier.id, contact_name="马俊", phone="13900000001",
                           hazmat_license_no="苏交运管许可危字示例001号", license_expiry=today + timedelta(days=300))
    p2 = LogisticsProvider(tenant_id=t.id, name="示例·顺途普货物流", contact_name="林峰", phone="13900000002")
    db.add_all([p1, p2])
    db.flush()
    v1 = Vehicle(tenant_id=t.id, provider_id=p1.id, plate_no="苏E·W1001", vehicle_type="危化品厢式车", is_hazmat=True,
                 capacity_kg=D(10000), permit_expiry=today + timedelta(days=20))
    v2 = Vehicle(tenant_id=t.id, provider_id=p1.id, plate_no="苏E·W1002", vehicle_type="槽罐车", is_hazmat=True,
                 capacity_kg=D(20000), permit_expiry=today + timedelta(days=200))
    v3 = Vehicle(tenant_id=t.id, provider_id=p2.id, plate_no="苏E·P2001", vehicle_type="厢式货车", is_hazmat=False, capacity_kg=D(8000))
    d1 = Driver(tenant_id=t.id, provider_id=p1.id, name="示例司机甲", phone="13700000001", qualification_no="示例危货从业001",
                qualification_expiry=today + timedelta(days=400))
    d2 = Driver(tenant_id=t.id, provider_id=p1.id, name="示例司机乙", phone="13700000002", qualification_no="示例危货从业002",
                qualification_expiry=today - timedelta(days=5))
    d3 = Driver(tenant_id=t.id, provider_id=p2.id, name="示例司机丙", phone="13700000003")
    db.add_all([v1, v2, v3, d1, d2, d3])
    db.commit()
    recent = shipped[-8:]
    for i, (so, sh) in enumerate(recent):
        hz = any(ctxp.is_hazardous for ctxp in prods if ctxp.id in {l.product_id for l in sh.lines})
        veh, drv, prov = (v1, d1, p1) if hz else (v3, d3, p2)
        try:
            dl = logistics.create(wh, sh.id, DeliveryIn(provider_id=prov.id, vehicle_id=veh.id, driver_id=drv.id,
                                                        tracking_no=f"YD{sh.doc_no[-6:]}"))
            db.commit()
        except Exception:
            db.rollback()
            continue
        if i < 5:
            logistics.track(wh, dl.id, "in_transit", "苏州绕城高速", "已发车")
            db.commit()
        if i < 3:
            lines = []
            if i == 0:  # signed short: one package leaked
                sl = sh.lines[0]
                lines = [SignedLineIn(shipment_line_id=sl.id, signed_qty=sl.settle_qty - D(25), remark="一桶渗漏拒收")]
            logistics.sign(wh, dl.id, SignIn(signed_by="示例收货员", lines=lines, remark="一桶外包装破损" if i == 0 else None))
            db.commit()
            attachments.save(wh, "delivery", dl.id, "签收回单.pdf", _pdf("送货签收回单（示例）", [f"运单 {dl.doc_no}", "收货人：示例收货员"]),
                             "pod", None)
            db.commit()
        elif i == 4:
            logistics.track(wh, dl.id, "exception", "嘉兴服务区", "车辆故障，等待换车")
            db.commit()

    # ------------------------------------------------ quality documents & qualifications
    for k, p in enumerate([p for p in prods if p.is_hazardous]):
        d = quality.create_document(buyer, QualityDocIn(
            doc_type="SDS", product_id=p.id, version="3.0", issue_date=today - timedelta(days=300),
            expiry_date=today + timedelta(days=25 if k == 0 else 700)))
        attachments.save(buyer, "quality_document", d.id, f"{p.name}_SDS.pdf",
                         _pdf(f"{p.name} 安全技术说明书（示例）", [f"CAS: {p.cas_no}", "1 化学品及企业标识", "2 危险性概述 ……（示例）"]), None, None)
        db.commit()
    for p in prods[:4]:
        quality.create_document(buyer, QualityDocIn(doc_type="TDS", product_id=p.id, version="2025版"))
    db.commit()
    batches = db.execute(select(InventoryBatch).where(InventoryBatch.tenant_id == t.id).order_by(InventoryBatch.id.desc())).scalars().all()
    for b in batches[:6]:
        d = quality.create_document(wh, QualityDocIn(doc_type="COA", product_id=b.product_id, batch_no=b.batch_no,
                                                     issue_date=today - timedelta(days=10),
                                                     test_results="主含量 99.85%；水分 0.03%；外观 无色透明液体（示例）"))
        attachments.save(wh, "quality_document", d.id, f"COA_{b.batch_no}.pdf", _pdf(f"质检报告 COA 批号 {b.batch_no}（示例）", ["主含量 99.85%"]), None, None)
        db.commit()
    # batch dates: one expired, one expiring soon
    if len(batches) > 8:
        batches[7].expiry_date = today - timedelta(days=3)
        batches[8].expiry_date = today + timedelta(days=18)
        db.commit()
    for i, s in enumerate(sups):
        quality.save_qualification(buyer, QualificationIn(party_type="supplier", party_id=s.id, cert_type="hazchem_license",
                                                          cert_no=s.license_no, issuer="示例市应急管理局",
                                                          issue_date=today - timedelta(days=700), expiry_date=s.license_expiry,
                                                          scope="甲醇、乙酸、丙酮等（示例）"))
        quality.save_qualification(buyer, QualificationIn(party_type="supplier", party_id=s.id, cert_type="business_license",
                                                          cert_no=f"91320000EXAMPLE{i}"))
    for i, c in enumerate(custs[:6]):
        quality.save_qualification(s1, QualificationIn(party_type="customer", party_id=c.id, cert_type="business_license",
                                                       cert_no=f"91330000CUST{i}", expiry_date=today + timedelta(days=15) if i == 1 else None))
    quality.save_qualification(boss, QualificationIn(party_type="company", cert_type="hazchem_license", cert_no="苏(苏)危化经字示例0001",
                                                     issuer="示例市应急管理局", expiry_date=today + timedelta(days=500),
                                                     scope="不带储存经营：甲醇、乙酸等（示例）"))
    db.commit()

    # complaint on a batch that went to customers
    row = db.execute(select(SalesShipmentLine, SalesShipment).join(SalesShipment, SalesShipment.id == SalesShipmentLine.shipment_id)
                     .where(SalesShipmentLine.tenant_id == t.id, SalesShipmentLine.batch_no != "")
                     .order_by(SalesShipmentLine.id.desc())).first()
    if row:
        sl, sh = row
        c, _ = quality.create_complaint(s1, ComplaintIn(customer_id=sh.customer_id, product_id=sl.product_id, batch_no=sl.batch_no,
                                                        shipment_id=sh.id, issue_type="含量不达标", severity="high",
                                                        description="客户来料检验主含量 98.6%，低于合同约定 ≥99.5%（示例）",
                                                        hold_batch=True), None)
        db.commit()
        quality.complaint_action(s1, c.id, "investigate", None)
        db.commit()
    row2 = db.execute(select(SalesShipmentLine, SalesShipment).join(SalesShipment, SalesShipment.id == SalesShipmentLine.shipment_id)
                      .where(SalesShipmentLine.tenant_id == t.id).order_by(SalesShipmentLine.id)).first()
    if row2:
        sl, sh = row2
        c2, _ = quality.create_complaint(s1, ComplaintIn(customer_id=sh.customer_id, product_id=sl.product_id, batch_no=sl.batch_no or None,
                                                         shipment_id=sh.id, issue_type="包装破损/泄漏", severity="low",
                                                         description="到货一桶外包装凹陷（示例）"), None)
        quality.update_complaint(s1, c2.id, ComplaintUpdateIn(root_cause="装卸不当", corrective_action="要求承运人加固", resolution="no_fault"))
        quality.complaint_action(s1, c2.id, "resolve", None)
        quality.complaint_action(s1, c2.id, "close", None)
        db.commit()

    # ------------------------------------------------ inquiries, quotations, supplier quotes, contracts
    p_a, p_b, p_c = prods[0], prods[1], prods[3]
    inq, _ = commercial.create_inquiry(s1, InquiryIn(customer_id=custs[0].id, contact="李华 139****", source="微信",
                                                     required_date=today + timedelta(days=10),
                                                     lines=[DocLineIn(product_id=p_a.id, unit="吨", qty=D(20), unit_price=D(3700))]), None)
    commercial.create_inquiry(s1, InquiryIn(prospect_name="示例·未来新材料（潜在客户）", contact="钱经理", source="展会",
                                            lines=[DocLineIn(product_id=p_c.id, unit="吨", qty=D(5))]), None)
    lost, _ = commercial.create_inquiry(s1, InquiryIn(customer_id=custs[2].id, source="电话",
                                                      lines=[DocLineIn(product_id=p_b.id, unit="吨", qty=D(30), unit_price=D(2600))]), None)
    commercial.inquiry_status(s1, lost.id, "lost", "价格高于竞争对手")
    db.commit()
    q1, _ = commercial.create_quotation(s1, QuotationIn(customer_id=custs[0].id, inquiry_id=inq.id, delivery_terms="送货上门，含运费",
                                                        payment_terms="月结30天", lines=[DocLineIn(product_id=p_a.id, unit="吨", qty=D(20), unit_price=D(3780))]), None)
    commercial.quotation_action(s1, q1.id, "send", None)
    q2, _ = commercial.create_quotation(s1, QuotationIn(customer_id=custs[4].id, quote_date=today - timedelta(days=40),
                                                        valid_until=today - timedelta(days=25),
                                                        lines=[DocLineIn(product_id=p_c.id, unit="吨", qty=D(3), unit_price=D(6200))]), None)
    q3, _ = commercial.create_quotation(s1, QuotationIn(customer_id=custs[2].id, lines=[
        DocLineIn(product_id=prods[8].id, unit="吨", qty=D(10), unit_price=D(4150))]), None)
    commercial.quotation_action(s1, q3.id, "send", None)
    db.commit()
    commercial.convert_quotation(s1, q3.id, ConvertIn(), None)
    db.commit()
    _ = q2
    for s, px, lead in ((sups[0], "3080", 5), (sups[1], "3020", 10), (sups[2], "3150", 3)):
        commercial.create_supplier_quote(buyer, SupplierQuoteIn(supplier_id=s.id, supplier_ref=f"BJ-{s.code}",
                                                                lines=[SupplierQuoteLineIn(product_id=p_a.id, unit="吨", qty=D(20),
                                                                                           unit_price=D(px), lead_days=lead)]), None)
    db.commit()
    ctr, _ = commercial.create_contract(s1, ContractIn(kind="sales", party_id=custs[1].id, title="2027年度溶剂供货框架合同（示例）",
                                                       contract_no="XS-2027-001", sign_date=today - timedelta(days=20),
                                                       start_date=today - timedelta(days=20), end_date=today + timedelta(days=345),
                                                       payment_terms="月结45天，银行承兑", delivery_terms="送货至客户仓库",
                                                       quality_terms="每批随货附COA，主含量≥99.5%",
                                                       lines=[DocLineIn(product_id=prods[7].id, unit="吨", qty=D(60), unit_price=D(10500))]), None)
    commercial.contract_action(boss, ctr.id, "activate", None)
    db.commit()
    o, _ = commercial.contract_to_order(s1, ctr.id, ConvertIn(), None)
    db.commit()
    o.lines[0].unit_qty  # keep draft (user can edit qty)
    pc, _ = commercial.create_contract(buyer, ContractIn(kind="purchase", party_id=sups[1].id, title="甲醇年度采购合同（示例）",
                                                         contract_no="CG-2027-003", start_date=today - timedelta(days=60),
                                                         end_date=today + timedelta(days=25), total_amount=D(500000),
                                                         payment_terms="款到发货"), None)
    commercial.contract_action(boss, pc.id, "activate", None)
    db.commit()

    # ------------------------------------------------ reservations, transfer, count
    pend = db.execute(select(SalesOrder).where(SalesOrder.tenant_id == t.id, SalesOrder.status == "approved")
                      .order_by(SalesOrder.id)).scalars().first()
    if pend:
        l = pend.lines[0]
        try:
            stock.reserve(s1 if pend.salesperson_id == users["sales1"].id else ctx("sales2"), pend, l, whs[0].id, "",
                          min(l.qty, D(500)), remark="客户要求优先保障")
            db.commit()
        except Exception:
            db.rollback()
    from app.models import InventoryBalance
    bal = db.execute(select(InventoryBalance).where(InventoryBalance.tenant_id == t.id, InventoryBalance.warehouse_id == whs[0].id,
                                                    InventoryBalance.qty >= 1000, InventoryBalance.batch_no != "")
                     .order_by(InventoryBalance.id)).scalars().first()
    if bal:
        try:
            stock.create_transfer(wh, TransferIn(from_warehouse_id=whs[0].id, to_warehouse_id=whs[1].id, remark="危化品移库",
                                                 lines=[TransferLineIn(product_id=bal.product_id, batch_no=bal.batch_no, qty=D(500))]), None)
            db.commit()
        except Exception:
            db.rollback()
    stock.create_count(wh, CountIn(warehouse_id=whs[1].id, remark="月末盘点（示例，盘点中）"), None)
    db.commit()

    # ------------------------------------------------ late freight & customer freight
    rc = db.execute(select(PurchaseReceipt).where(PurchaseReceipt.tenant_id == t.id).order_by(PurchaseReceipt.id.desc())).scalars().first()
    if rc:
        cost_adjust.create(buyer, CostAdjustIn(doc_type="purchase_receipt", doc_id=rc.id, remark="运费发票后到（示例）",
                                               charges=[ChargeIn(amount=D(860), supplier_id=carrier.id)]), None)
        db.commit()
    stocked = [p for p in prods[:12]]
    for p in stocked:
        so, _ = sales.create_order(s1, SalesOrderIn(customer_id=custs[0].id, delivery_date=today + timedelta(days=2),
                                                    lines=[OrderLineIn(product_id=p.id, unit="吨", qty=D("0.5"),
                                                                       unit_price=(p.sale_price * 1000).quantize(D("1")))]), None)
        sales.transition(boss, so.id, "approve")
        db.commit()
        try:
            sh, _ = sales.ship(wh, so.id, ShipmentIn(warehouse_id=whs[0].id, carrier=p1.name, vehicle_no=v1.plate_no, driver=d1.name,
                                                     lines=[FulfilLineIn(order_line_id=so.lines[0].id, qty=D(500))],
                                                     charges=[ChargeIn(amount=D(300), supplier_id=carrier.id)],
                                                     customer_charges=[CustomerChargeIn(amount=D(200), remark="送货运费")]), None)
            db.commit()
            logistics.create(wh, sh.id, DeliveryIn(provider_id=p1.id, vehicle_id=v2.id, driver_id=d1.id))
            db.commit()
            break
        except Exception:
            db.rollback()

    # ------------------------------------------------ sales-linked purchase (auto-reserved) and supplier direct ship
    so_l, _ = sales.create_order(s1, SalesOrderIn(customer_id=custs[3].id, delivery_date=today + timedelta(days=7),
                                                  lines=[OrderLineIn(product_id=prods[15].id, unit="吨", qty=D(2), unit_price=D(18200))]), None)
    sales.transition(boss, so_l.id, "approve")
    db.commit()
    po_l, _ = procurement.create_linked_po(buyer, so_l.id, LinkedPOIn(supplier_id=sups[1].id, lines=[
        LinkedPOLineIn(sales_order_line_id=so_l.lines[0].id, unit="吨", qty=D(2), unit_price=D(15100))]), None)
    purchase.transition(boss, po_l.id, "approve")
    db.commit()
    purchase.receive(wh, po_l.id, ReceiptIn(warehouse_id=whs[0].id, lines=[FulfilLineIn(order_line_id=po_l.lines[0].id, qty=D(2000),
                                                                                         batch_no=f"LK{today:%y%m%d}01",
                                                                                         mfg_date=today - timedelta(days=5))]), None)
    db.commit()
    so_d, _ = sales.create_order(ctx("sales2"), SalesOrderIn(customer_id=custs[9].id, lines=[
        OrderLineIn(product_id=prods[1].id, unit="吨", qty=D(30), unit_price=D(2830))]), None)
    sales.transition(boss, so_d.id, "approve")
    db.commit()
    po_d, _ = procurement.create_linked_po(buyer, so_d.id, LinkedPOIn(supplier_id=sups[1].id, direct_ship=True, lines=[
        LinkedPOLineIn(sales_order_line_id=so_d.lines[0].id, unit="吨", qty=D(30), unit_price=D(2380))]), None)
    purchase.transition(boss, po_d.id, "approve")
    db.commit()
    procurement.direct_ship(wh, po_d.id, DirectShipIn(carrier=p1.name, vehicle_no=v2.plate_no, driver=d1.name,
                                                      lines=[DirectShipLineIn(order_line_id=po_d.lines[0].id, qty=D(30020),
                                                                              settle_qty=D(30000), sales_settle_qty=D(29980))],
                                                      charges=[ChargeIn(amount=D(1500), supplier_id=carrier.id)]), None)
    db.commit()
    _ = (datetime, timezone, StatusIn, fin, admin, accts)
