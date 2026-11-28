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

# Fields a reading must contain before the checks that depend on it can run. A document with
# any of these empty goes to staff review (R30/R31): the checks that compare them would
# otherwise skip as ok and the run could be approved with nothing verified.
KEY_FIELDS_BY_TYPE: dict[DocType, list[str]] = {
    DocType.GST_CERTIFICATE: ["gstin", "legal_name"],
    DocType.PAN_CARD: ["pan", "name"],
    DocType.BANK_PROOF: ["account_holder_name"],  # + the account itself, see below
    DocType.ADDRESS_PROOF: ["name", "address", "document_date"],
    DocType.VAT_CERTIFICATE: ["vat_number", "legal_name"],
}
# The bank account itself: account number and IFSC for an Indian vendor, IBAN for an EU one.
BANK_ACCOUNT_KEY_FIELDS: dict[str, list[str]] = {
    "IN": ["account_number", "ifsc"],
    "EU": ["iban"],
}

# Plain-English field names for staff- and vendor-facing sentences (lower case mid-sentence).
FIELD_LABELS: dict[str, str] = {
    "gstin": "GSTIN", "legal_name": "legal name", "trade_name": "trade name",
    "address": "address", "pincode": "PIN/postal code", "registration_date": "registration date",
    "pan": "PAN", "name": "name", "account_number": "account number", "ifsc": "IFSC code",
    "iban": "IBAN", "account_holder_name": "account holder name", "bank_name": "bank name",
    "document_date": "document date", "vat_number": "VAT number", "country": "country",
}


def field_label(name: str) -> str:
    return FIELD_LABELS.get(name, name.replace("_", " "))


def _bank_region(country: str | None) -> str | None:
    """IN for an Indian vendor, EU for any other given country (as intake's required-documents
    rule does), None when the country is not known."""
    if not country or not country.strip():
        return None
    return "IN" if country.strip().upper() in ("IN", "INDIA") else "EU"


def missing_key_fields(
    doc_type: DocType, fields: dict[str, ExtractedField], country: str | None = None
) -> list[str]:
    """Key fields of this document type that were not read (no value), in table order.

    Bank proof also needs the account: account number + IFSC (India) or IBAN (EU). Without a
    country either set will do; if neither is complete, the set closest to complete is reported.
    """
    def empty(name: str) -> bool:
        f = fields.get(name)
        return f is None or not (f.value or "").strip()

    missing = [n for n in KEY_FIELDS_BY_TYPE.get(doc_type, []) if empty(n)]
    if doc_type == DocType.BANK_PROOF:
        region = _bank_region(country)
        groups = ([BANK_ACCOUNT_KEY_FIELDS[region]] if region
                  else list(BANK_ACCOUNT_KEY_FIELDS.values()))
        if not any(not any(empty(n) for n in g) for g in groups):
            closest = min(groups, key=lambda g: sum(empty(n) for n in g))
            missing += [n for n in closest if empty(n)]
    return missing
