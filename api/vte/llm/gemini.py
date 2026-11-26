from datetime import date

from google import genai
from google.genai import errors, types
from pydantic import BaseModel

from vte.config import get_settings
from vte.llm.base import LLMUnavailable, RetryableLLMError
from vte.llm.prompts import EXTRACT_PROMPT
from vte.llm.schemas import DocumentInput, ExtractedField, Extraction, WrittenMessage
from vte.models import DocType


class _FieldItem(BaseModel):
    name: str
    value: str | None
    confidence: float


class _GeminiExtraction(BaseModel):
    """List-shaped twin of Extraction: the Gemini Developer API rejects dict[str, X] schemas."""

    doc_type: DocType
    fields: list[_FieldItem]
    issued_on: date | None = None
    raw_notes: str | None = None


def _map_error(e: Exception) -> Exception:
    if isinstance(e, errors.APIError):
        code = e.code or 0
        if code == 429 or code >= 500:
            return RetryableLLMError(f"Gemini {code}: {e}")
    return e


class GeminiProvider:
    def __init__(self, api_key: str | None = None, model: str | None = None):
        settings = get_settings()
        self._model = model or settings.gemini_model
        self._client = genai.Client(api_key=api_key or settings.gemini_api_key)

    async def _generate(self, contents: list, schema: type[BaseModel]):
        try:
            response = await self._client.aio.models.generate_content(
                model=self._model,
                contents=contents,
                config=types.GenerateContentConfig(
                    response_mime_type="application/json", response_schema=schema
                ),
            )
        except Exception as e:
            raise _map_error(e) from e
        if not isinstance(response.parsed, schema):
            raise LLMUnavailable("Gemini returned no parseable structured output")
        return response.parsed

    async def extract(self, doc: DocumentInput) -> Extraction:
        parsed = await self._generate(
            [types.Part.from_bytes(data=doc.content, mime_type=doc.mime), EXTRACT_PROMPT],
            _GeminiExtraction,
        )
        return Extraction(
            doc_type=parsed.doc_type,
            fields={
                f.name: ExtractedField(value=f.value, confidence=f.confidence)
                for f in parsed.fields
            },
            issued_on=parsed.issued_on,
            raw_notes=parsed.raw_notes,
        )

    async def write_message(self, prompt: str) -> WrittenMessage:
        return await self._generate([prompt], WrittenMessage)
