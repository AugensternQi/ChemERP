from datetime import date

from pydantic import BaseModel, Field


class QualityDocIn(BaseModel):
    doc_type: str = Field(pattern="^(SDS|TDS|COA|OTHER)$")
    product_id: int
    batch_no: str | None = Field(default=None, max_length=60)
    supplier_id: int | None = None
    title: str | None = Field(default=None, max_length=200)
    version: str | None = Field(default=None, max_length=30)
    language: str = Field(default="zh", max_length=10)
    issue_date: date | None = None
    expiry_date: date | None = None
    test_results: str | None = None
    remark: str | None = None


class QualificationIn(BaseModel):
    party_type: str = Field(pattern="^(supplier|customer|company)$")
    party_id: int | None = None
    cert_type: str = Field(max_length=30)
    cert_no: str | None = Field(default=None, max_length=100)
    issuer: str | None = Field(default=None, max_length=200)
    scope: str | None = None
    issue_date: date | None = None
    expiry_date: date | None = None
    remark: str | None = None


class ComplaintIn(BaseModel):
    customer_id: int
    product_id: int
    batch_no: str | None = Field(default=None, max_length=60)
    shipment_id: int | None = None
    complaint_date: date | None = None
    issue_type: str = Field(min_length=1, max_length=30)
    severity: str = Field(default="medium", pattern="^(low|medium|high)$")
    description: str = Field(min_length=1)
    hold_batch: bool = False  # freeze the batch at once (all warehouses)


class ComplaintUpdateIn(BaseModel):
    root_cause: str | None = None
    corrective_action: str | None = None
    resolution: str | None = Field(default=None, pattern="^(return|replace|discount|no_fault|other)$")
    severity: str | None = Field(default=None, pattern="^(low|medium|high)$")
    owner_id: int | None = None


class ComplaintActionIn(BaseModel):
    note: str | None = Field(default=None, max_length=500)
