from typing import Literal, Protocol

from vte.llm.schemas import DocumentInput, Extraction, WrittenMessage

# Why a call is being retried; shown to staff while the run waits.
WaitReason = Literal["rate_limit", "server_busy", "timeout"]


class LLMUnavailable(Exception):
    """Retries exhausted, or the model output could not be used."""


class UnparseableOutput(LLMUnavailable):
    """The model answered but gave no usable structured output (a model-quality failure)."""


class RetryableLLMError(Exception):
    """Rate-limit (429), 5xx, dropped connection or timeout: worth retrying with back-off."""

    def __init__(self, message: str = "", reason: WaitReason = "server_busy"):
        super().__init__(message)
        self.reason: WaitReason = reason


class LLMProvider(Protocol):
    async def extract(self, doc: DocumentInput) -> Extraction: ...

    async def write_message(self, prompt: str) -> WrittenMessage: ...
