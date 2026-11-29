from vte.llm.schemas import FIELDS_BY_TYPE

PROMPT_VERSION = "v1"  # part of every extraction cache key: do not change (R32)
# Part of every message cache key only; bump when MESSAGE_PROMPT changes.
MESSAGE_PROMPT_VERSION = "m1"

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

# The model sees only the decision kind, the company's own name, the request items and the
# portal link, inside the draft. Never checks, evidence, issue codes or other vendors' details.
MESSAGE_PROMPT = """You write a short email from a vendor onboarding team to a vendor.

Rewrite the draft below in a friendly, professional tone.
Rules:
- Keep every numbered request, in the same order, as a numbered list (1., 2., ...). Do not add, merge, drop or reinterpret requests.
- Keep the link placeholder [PORTAL_LINK] exactly as written, once, in the body. Add no other links.
- Keep exactly the same number of numbered requests.
- Do not add any facts, reasons, names, numbers or promises that are not in the draft.
- Plain text only, no markdown.

Decision: {decision}
Company: {company}

--- DRAFT ---
{draft}"""
