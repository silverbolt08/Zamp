from vte.llm.schemas import FIELDS_BY_TYPE

PROMPT_VERSION = "v1"

_FIELD_LIST = "\n".join(f"- {t.value}: {', '.join(f)}" for t, f in FIELDS_BY_TYPE.items())

EXTRACT_PROMPT = f"""You read a vendor onboarding document and extract structured fields.

Rules:
- Identify the document type from its content, never from the file name. Use UNKNOWN if it is none of the supported types.
- Fill only fields that are actually printed on the document. Never guess or infer a value; use null when absent or illegible.
- Give each field a confidence between 0 and 1 reflecting how clearly you read it.
- Copy values exactly as printed. Report the issue/registration date of the document as issued_on when present.
- You only read the document. You do not judge whether it is valid or genuine.

Supported document types and their fields:
{_FIELD_LIST}
"""
