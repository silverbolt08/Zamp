from datetime import date

from pydantic import BaseModel

from vte.models import DocType


class DocumentInput(BaseModel):
    sha256: str
    mime: str
    content: bytes


class ExtractedField(BaseModel):
    value: str | None
    confidence: float  # 0-1, model self-report


class Extraction(BaseModel):
    doc_type: DocType
    fields: dict[str, ExtractedField]
    issued_on: date | None = None
    raw_notes: str | None = None


class WrittenMessage(BaseModel):
    subject: str
    body: str


FIELDS_BY_TYPE: dict[DocType, list[str]] = {
    DocType.GST_CERTIFICATE: [
        "gstin", "legal_name", "trade_name", "address", "pincode", "registration_date",
    ],
    DocType.PAN_CARD: ["pan", "name"],
    DocType.BANK_PROOF: [
        "account_number", "ifsc", "iban", "account_holder_name", "bank_name",
    ],
    DocType.ADDRESS_PROOF: ["name", "address", "pincode", "document_date"],
    DocType.VAT_CERTIFICATE: ["vat_number", "legal_name", "country", "address"],
}
