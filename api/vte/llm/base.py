from typing import Protocol

from vte.llm.schemas import DocumentInput, Extraction, WrittenMessage


class LLMUnavailable(Exception):
    """Retries exhausted, or the model output could not be used."""


class RetryableLLMError(Exception):
    """Rate-limit (429), 5xx or timeout: worth retrying with back-off."""


class LLMProvider(Protocol):
    async def extract(self, doc: DocumentInput) -> Extraction: ...

    async def write_message(self, prompt: str) -> WrittenMessage: ...
