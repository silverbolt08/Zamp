import logging
import time
from datetime import date

import httpx
from google import genai
from google.genai import errors, types
from pydantic import BaseModel

from vte.config import get_settings
from vte.llm.base import LLMUnavailable, RetryableLLMError, UnparseableOutput
from vte.llm.prompts import EXTRACT_PROMPT
from vte.llm.schemas import DocumentInput, ExtractedField, Extraction, WrittenMessage
from vte.models import DocType

log = logging.getLogger(__name__)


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
    """429 -> rate_limit; 5xx or a dropped connection -> server_busy; a transport timeout ->
    timeout. Anything else (400, auth, ...) is returned as-is and is not retried."""
    if isinstance(e, errors.APIError):
        code = e.code or 0
        if code == 429:
            return RetryableLLMError(f"Gemini {code}: {e}", reason="rate_limit")
        if code >= 500:
            return RetryableLLMError(f"Gemini {code}: {e}", reason="server_busy")
    elif isinstance(e, httpx.TimeoutException):
        return RetryableLLMError(f"Gemini timed out: {e!r}", reason="timeout")
    elif isinstance(e, httpx.TransportError):
        return RetryableLLMError(f"Gemini connection failed: {e!r}", reason="server_busy")
    return e


class GeminiProvider:
    """One Gemini model. The client is created on the first call, so the app starts (and a
    provider can be built) without an API key; a call without a key raises LLMUnavailable."""

    def __init__(self, api_key: str | None = None, model: str | None = None):
        settings = get_settings()
        self.model = model or settings.gemini_model
        self._api_key = api_key if api_key is not None else settings.gemini_api_key
        self._client: genai.Client | None = None
        self._answered: set[str] = set()

    def _get_client(self) -> genai.Client:
        if not self._api_key:
            raise LLMUnavailable("GEMINI_API_KEY is not set")
        if self._client is None:
            self._client = genai.Client(api_key=self._api_key)
        return self._client

    async def _generate(self, contents: list, schema: type[BaseModel]):
        client = self._get_client()
        try:
            response = await client.aio.models.generate_content(
                model=self.model,
                contents=contents,
                config=types.GenerateContentConfig(
                    response_mime_type="application/json", response_schema=schema
                ),
            )
        except Exception as e:
            raise _map_error(e) from e
        if not isinstance(response.parsed, schema):
            raise UnparseableOutput(f"Gemini {self.model} returned no parseable structured output")
        return response.parsed

    async def extract(self, doc: DocumentInput) -> Extraction:
        t0 = time.monotonic()
        parsed = await self._generate(
            [types.Part.from_bytes(data=doc.content, mime_type=doc.mime), EXTRACT_PROMPT],
            _GeminiExtraction,
        )
        log.info("document %s read by %s in %.1f s", doc.sha256[:12], self.model,
                 time.monotonic() - t0)
        self._answered.add(doc.sha256)
        return Extraction(
            doc_type=parsed.doc_type,
            fields={
                f.name: ExtractedField(value=f.value, confidence=f.confidence)
                for f in parsed.fields
            },
            issued_on=parsed.issued_on,
            raw_notes=parsed.raw_notes,
        )

    def answered_by(self, sha256: str) -> str | None:
        return self.model if sha256 in self._answered else None

    async def write_message(self, prompt: str) -> WrittenMessage:
        return await self._generate([prompt], WrittenMessage)
