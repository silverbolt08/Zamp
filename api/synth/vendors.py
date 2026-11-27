"""Synthetic vendor and document specifications.

A `VendorSpec` is what the vendor typed into the onboarding form plus the documents they
upload. Each `DocSpec` prints the form values by default; `values` overrides individual
printed fields (a scenario's deliberate mismatch). An override of "" suppresses the field.
"""
from datetime import date
from typing import Literal

from pydantic import BaseModel, Field

from vte.models import DocType


class DocSpec(BaseModel):
    doc_type: DocType
    issued_on: date
    values: dict[str, str] = Field(default_factory=dict)  # overrides of the form defaults
    layout: int = Field(0, ge=0, le=2)
    fmt: Literal["pdf", "png"] = "pdf"
    rotate: int = 0  # degrees counter-clockwise, PNG only
    blur: float = Field(0.0, ge=0)  # GaussianBlur radius, PNG only
    edited_with: str | None = None  # rewrites /Producer, /Creator and bumps /ModDate (PDF)
    omit: bool = False  # vendor never uploaded it; callers must not render it
    filename: str | None = None  # the name the vendor uploaded it under


class VendorSpec(BaseModel):
    company_name: str
    legal_name: str
    trade_name: str
    country: Literal["IN", "DE", "FR", "NL"]
    # India-only
    pan: str | None = None
    gstin: str | None = None
    bank_account: str | None = None
    ifsc: str | None = None
    # EU-only
    vat_number: str | None = None
    iban: str | None = None
    # common
    account_holder_name: str
    address: str
    pincode: str
    phone: str
    email: str
    signatory_name: str
    registry_status: Literal["Active", "Cancelled", "Suspended"] = "Active"
    docs: list[DocSpec] = Field(default_factory=list)

    @property
    def is_india(self) -> bool:
        return self.country == "IN"


class SeedIdentifiers(BaseModel):
    """The identifier values the vendor graph links on (form-field names)."""
    country: Literal["IN", "DE", "FR", "NL"] = "IN"
    gstin: str | None = None
    pan: str | None = None
    bank_account: str | None = None
    ifsc: str | None = None
    vat_number: str | None = None
    iban: str | None = None
    phone: str
    email: str
    address: str
    pincode: str
    signatory_name: str


class SeedVendor(BaseModel):
    """A vendor already known to the graph before any scenario runs."""
    name: str
    status: Literal["APPROVED", "REJECTED", "UNDER_REVIEW"]
    identifiers: SeedIdentifiers

    def submission(self) -> dict:
        """The seed as a form submission (legal name + identifier fields), for graph upserts."""
        return {"legal_name": self.name, **self.identifiers.model_dump(exclude_none=True)}
