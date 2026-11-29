from dataclasses import dataclass
from datetime import datetime
from enum import Enum
from typing import Any, Literal
from uuid import UUID

from pydantic import BaseModel, computed_field, model_validator


class DocType(str, Enum):
    GST_CERTIFICATE = "GST_CERTIFICATE"
    PAN_CARD = "PAN_CARD"
    BANK_PROOF = "BANK_PROOF"
    ADDRESS_PROOF = "ADDRESS_PROOF"
    VAT_CERTIFICATE = "VAT_CERTIFICATE"
    UNKNOWN = "UNKNOWN"


class Stage(str, Enum):
    intake = "intake"
    extraction = "extraction"
    format = "format"
    consistency = "consistency"
    integrity = "integrity"
    sanctions = "sanctions"
    graph = "graph"
    decision = "decision"
    communication = "communication"


class RunStatus(str, Enum):
    QUEUED = "QUEUED"
    RUNNING = "RUNNING"
    PENDING_VENDOR = "PENDING_VENDOR"
    PENDING_STAFF = "PENDING_STAFF"
    APPROVED = "APPROVED"
    REJECTED = "REJECTED"
    INTERRUPTED = "INTERRUPTED"
    ERROR = "ERROR"


class Outcome(str, Enum):
    ok = "ok"
    vendor_action = "vendor_action"
    staff_review = "staff_review"
    hard_fail = "hard_fail"


class IssueCode(str, Enum):
    # hard_fail
    GSTIN_CANCELLED = "GSTIN_CANCELLED"
    GSTIN_SUSPENDED = "GSTIN_SUSPENDED"
    REGISTRY_GSTIN_MISMATCH = "REGISTRY_GSTIN_MISMATCH"
    SANCTIONS_HIT = "SANCTIONS_HIT"
    SHARED_BANK_WITH_REJECTED = "SHARED_BANK_WITH_REJECTED"
    SHARED_PAN_WITH_REJECTED = "SHARED_PAN_WITH_REJECTED"
    # vendor_action
    DOC_MISSING = "DOC_MISSING"
    DOC_STALE = "DOC_STALE"
    DOC_UNREADABLE = "DOC_UNREADABLE"
    FIELD_INVALID = "FIELD_INVALID"
    FIELD_MISMATCH = "FIELD_MISMATCH"
    BANK_ACCOUNT_NOT_IN_COMPANY_NAME = "BANK_ACCOUNT_NOT_IN_COMPANY_NAME"
    NAME_MISMATCH = "NAME_MISMATCH"
    # staff_review
    LOW_CONFIDENCE = "LOW_CONFIDENCE"
    GSTIN_NOT_IN_REGISTRY = "GSTIN_NOT_IN_REGISTRY"
    REGISTRY_NAME_PARTIAL = "REGISTRY_NAME_PARTIAL"
    NAME_PARTIAL_MATCH = "NAME_PARTIAL_MATCH"
    EDIT_METADATA = "EDIT_METADATA"
    SANCTIONS_POSSIBLE = "SANCTIONS_POSSIBLE"
    GRAPH_LINK_REVIEW = "GRAPH_LINK_REVIEW"
    VENDOR_NOTE = "VENDOR_NOTE"


STATUS_OF_OUTCOME: dict[Outcome, str] = {
    Outcome.ok: "pass",
    Outcome.staff_review: "warn",
    Outcome.vendor_action: "fail",
    Outcome.hard_fail: "fail",
}


class Evidence(BaseModel):
    document_id: str | None = None
    document_type: DocType | None = None
    field: str | None = None
    extracted_value: str | None = None
    reference_value: str | None = None  # staff only
    confidence: float | None = None


class CheckResult(BaseModel):
    check_id: str
    stage: Stage
    outcome: Outcome
    status: Literal["pass", "warn", "fail"]  # always derived from outcome
    issue_code: IssueCode | None
    severity: float
    summary: str
    vendor_text: str | None
    rule_text: str
    evidence: list[Evidence]
    depends_on: list[str]
    attempt: int = 1

    @model_validator(mode="before")
    @classmethod
    def _derive_status(cls, data: Any) -> Any:
        if isinstance(data, dict) and "outcome" in data:
            expected = STATUS_OF_OUTCOME[Outcome(data["outcome"])]
            if data.get("status", expected) != expected:
                raise ValueError(f"status {data['status']!r} inconsistent with outcome")
            data = {**data, "status": expected}
        return data


class Decision(BaseModel):
    status: Literal["APPROVED", "PENDING_VENDOR", "PENDING_STAFF", "REJECTED"]
    reasons: list[str]
    risk_score: int
    risk_breakdown: list[tuple[str, float]]


class DocumentMeta(BaseModel):
    id: UUID
    filename: str
    mime: str
    size_bytes: int
    doc_type: str | None = None
    source: str
    attempt: int


@dataclass
class DocumentRow:
    id: UUID
    run_id: UUID
    filename: str
    mime: str
    size_bytes: int
    sha256: str
    content: bytes
    doc_type: str | None
    source: str
    attempt: int


class RunSummary(BaseModel):
    id: UUID
    dataset: str
    scenario_id: str | None = None
    company_name: str | None = None
    status: str
    risk_score: int | None = None
    created_at: datetime
    pending_since: datetime | None = None
    decided_at: datetime | None = None


class MessageOut(BaseModel):
    """A stored message (staff API only; the portal never returns messages)."""
    id: UUID
    audience: Literal["vendor", "staff"]
    subject: str
    body: str
    recipient: str
    delivery: str
    provider_id: str | None = None
    source: str | None = None  # "llm" | "template"; None for staff messages
    portal_url: str | None = None
    created_at: datetime


class RunDetail(BaseModel):
    id: UUID
    dataset: str
    scenario_id: str | None = None
    status: str
    submission: dict
    checks: dict[str, CheckResult]
    decision: Decision | None = None
    human_decision: dict | None = None
    risk_score: int | None = None
    documents: list[DocumentMeta]
    created_at: datetime
    updated_at: datetime
    pending_since: datetime | None = None
    decided_at: datetime | None = None
    # Staff only: the vendor's portal link while its token is open (not closed, not expired).
    portal_url: str | None = None
    messages: list[MessageOut] = []

    @computed_field
    @property
    def final_decision_by(self) -> Literal["rules", "staff"] | None:
        """Who made the final APPROVED / REJECTED: staff (after staff review) or the rules.
        None while the run is not decided. `decision` is always the rule decision."""
        if self.status not in ("APPROVED", "REJECTED"):
            return None
        return "staff" if self.human_decision else "rules"
