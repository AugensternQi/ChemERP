"""Chemical compliance documents (SDS/TDS/COA), qualifications (资质证照) and quality complaints."""
from datetime import date, datetime

from sqlalchemy import BigInteger, CheckConstraint, Date, DateTime, ForeignKey, String, Text, UniqueConstraint
from sqlalchemy.orm import Mapped, mapped_column

from app.models.base import Base, IdMixin, TenantMixin, TimestampMixin

QDOC_TYPES = {"SDS": "安全技术说明书 SDS", "TDS": "技术数据表 TDS", "COA": "质检报告 COA", "OTHER": "其他文件"}
CERT_TYPES = {"business_license": "营业执照", "hazchem_license": "危险化学品经营许可证",
              "production_license": "安全生产许可证", "precursor_record": "易制毒化学品备案证明",
              "explosive_precursor": "易制爆化学品备案", "iso9001": "ISO9001 质量体系认证", "other": "其他资质"}
COMPLAINT_STATUS = {"open": "待处理", "investigating": "调查中", "resolved": "已处理", "closed": "已关闭"}


class QualityDocument(IdMixin, TenantMixin, TimestampMixin, Base):
    """SDS/TDS per product (versioned: a new active version supersedes older ones); COA per product batch."""
    __tablename__ = "quality_documents"
    __table_args__ = (
        CheckConstraint("doc_type IN ('SDS','TDS','COA','OTHER')", name="ck_qdoc_type"),
        CheckConstraint("status IN ('active','superseded')", name="ck_qdoc_status"),
        CheckConstraint("doc_type <> 'COA' OR batch_no IS NOT NULL", name="ck_qdoc_coa_batch"),
    )
    doc_type: Mapped[str] = mapped_column(String(10), nullable=False)
    product_id: Mapped[int] = mapped_column(BigInteger, ForeignKey("products.id"), nullable=False, index=True)
    batch_no: Mapped[str | None] = mapped_column(String(60), index=True)
    supplier_id: Mapped[int | None] = mapped_column(BigInteger, ForeignKey("suppliers.id"))
    title: Mapped[str] = mapped_column(String(200), nullable=False)
    version: Mapped[str | None] = mapped_column(String(30))
    language: Mapped[str] = mapped_column(String(10), nullable=False, default="zh")
    issue_date: Mapped[date | None] = mapped_column(Date)
    expiry_date: Mapped[date | None] = mapped_column(Date, index=True)  # SDS review date / COA validity
    status: Mapped[str] = mapped_column(String(12), nullable=False, default="active")
    test_results: Mapped[str | None] = mapped_column(Text)  # COA key results, e.g. 含量 99.82%
    remark: Mapped[str | None] = mapped_column(Text)
    created_by: Mapped[int | None] = mapped_column(BigInteger, ForeignKey("users.id"))


class Qualification(IdMixin, TenantMixin, TimestampMixin, Base):
    """资质证照 of a supplier, a customer, or our own company (party_type='company')."""
    __tablename__ = "qualifications"
    __table_args__ = (
        CheckConstraint("party_type IN ('supplier','customer','company')", name="ck_qual_party_type"),
        CheckConstraint("(party_type = 'supplier' AND supplier_id IS NOT NULL AND customer_id IS NULL) OR "
                        "(party_type = 'customer' AND customer_id IS NOT NULL AND supplier_id IS NULL) OR "
                        "(party_type = 'company' AND supplier_id IS NULL AND customer_id IS NULL)", name="ck_qual_party"),
    )
    party_type: Mapped[str] = mapped_column(String(10), nullable=False)
    supplier_id: Mapped[int | None] = mapped_column(BigInteger, ForeignKey("suppliers.id"), index=True)
    customer_id: Mapped[int | None] = mapped_column(BigInteger, ForeignKey("customers.id"), index=True)
    cert_type: Mapped[str] = mapped_column(String(30), nullable=False)
    cert_no: Mapped[str | None] = mapped_column(String(100))
    issuer: Mapped[str | None] = mapped_column(String(200))
    scope: Mapped[str | None] = mapped_column(Text)  # licensed scope, e.g. 经营品种
    issue_date: Mapped[date | None] = mapped_column(Date)
    expiry_date: Mapped[date | None] = mapped_column(Date, index=True)
    remark: Mapped[str | None] = mapped_column(Text)
    created_by: Mapped[int | None] = mapped_column(BigInteger, ForeignKey("users.id"))


class QualityComplaint(IdMixin, TenantMixin, TimestampMixin, Base):
    """质量投诉 from a customer about a product batch; drives batch hold and affected-batch traceability."""
    __tablename__ = "quality_complaints"
    __table_args__ = (
        UniqueConstraint("tenant_id", "doc_no", name="uq_qc_doc_no"),
        UniqueConstraint("tenant_id", "idempotency_key", name="uq_qc_idem"),
        CheckConstraint("status IN ('open','investigating','resolved','closed')", name="ck_qc_status"),
        CheckConstraint("severity IN ('low','medium','high')", name="ck_qc_severity"),
    )
    doc_no: Mapped[str] = mapped_column(String(40), nullable=False)
    customer_id: Mapped[int] = mapped_column(BigInteger, ForeignKey("customers.id"), nullable=False, index=True)
    product_id: Mapped[int] = mapped_column(BigInteger, ForeignKey("products.id"), nullable=False, index=True)
    batch_no: Mapped[str | None] = mapped_column(String(60), index=True)
    shipment_id: Mapped[int | None] = mapped_column(BigInteger, ForeignKey("sales_shipments.id"))
    complaint_date: Mapped[date] = mapped_column(Date, nullable=False)
    issue_type: Mapped[str] = mapped_column(String(30), nullable=False)
    severity: Mapped[str] = mapped_column(String(10), nullable=False, default="medium")
    description: Mapped[str] = mapped_column(Text, nullable=False)
    status: Mapped[str] = mapped_column(String(15), nullable=False, default="open")
    root_cause: Mapped[str | None] = mapped_column(Text)
    corrective_action: Mapped[str | None] = mapped_column(Text)
    resolution: Mapped[str | None] = mapped_column(String(30))  # return / replace / discount / no_fault
    supplier_id: Mapped[int | None] = mapped_column(BigInteger, ForeignKey("suppliers.id"))  # traced batch source
    owner_id: Mapped[int | None] = mapped_column(BigInteger, ForeignKey("users.id"))
    closed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    created_by: Mapped[int | None] = mapped_column(BigInteger, ForeignKey("users.id"))
    idempotency_key: Mapped[str | None] = mapped_column(String(80))
