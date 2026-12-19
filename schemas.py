from typing import List, Optional, Literal
from pydantic import BaseModel, Field


class PartyInfo(BaseModel):
    name: Optional[str] = None


class Parties(BaseModel):
    landlord: PartyInfo = Field(default_factory=PartyInfo)
    tenant: PartyInfo = Field(default_factory=PartyInfo)


class PropertyInfo(BaseModel):
    address: Optional[str] = None


class LeasePeriod(BaseModel):
    start_date: Optional[str] = Field(None, description="YYYY-MM-DD 格式")
    end_date: Optional[str] = Field(None, description="YYYY-MM-DD 格式")


class PaymentInfo(BaseModel):
    monthly_rent: Optional[float] = None
    deposit: Optional[float] = None
    payment_due_day: Optional[int] = None


class ClauseItem(BaseModel):
    clause_id: str
    category: str
    text: str


class ExtractedContract(BaseModel):
    contract_type: str = "residential_lease"
    parties: Parties = Field(default_factory=Parties)
    property_info: PropertyInfo = Field(default_factory=PropertyInfo)
    lease_period: LeasePeriod = Field(default_factory=LeasePeriod)
    payment: PaymentInfo = Field(default_factory=PaymentInfo)
    review_period_days: Optional[int] = None
    termination_clause_present: bool = False
    repair_responsibility_present: bool = False
    utility_clause_present: bool = False
    clauses: List[ClauseItem] = Field(default_factory=list)


FindingType = Literal[
    "OBJECTIVE_MISSING_ITEM",
    "OBJECTIVE_RULE_VIOLATION",
    "PROHIBITED_CLAUSE",
    "TEXT_CONTRADICTION",
    "POSSIBLE_LEGAL_RISK",
    "NEEDS_PROFESSIONAL_REVIEW",
]


class Finding(BaseModel):
    id: str
    type: FindingType
    rule: str
    severity: Literal["high", "medium", "low"]
    clause_text: str
    extracted_value: Optional[str] = None
    explanation: str
    source_id: Optional[str] = None
    insufficient_evidence: bool = False
    requires_professional_review: bool = False


class ReviewOutput(BaseModel):
    completeness_score: int = Field(..., ge=0, le=10)
    findings: List[Finding] = Field(default_factory=list)
    summary: str


class RevisedContractOutput(BaseModel):
    revised_contract_text: str = Field(
        ..., description="依內政部住宅租賃定型化契約範本格式修正後的完整契約全文"
    )
    revision_notes: List[str] = Field(
        default_factory=list, description="逐條說明修改、刪除或增補的項目與對應法規依據"
    )
    unresolved_placeholders: List[str] = Field(
        default_factory=list, description="需由出租人與承租人自行確認或補填的欄位"
    )