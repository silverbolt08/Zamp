"""Backup model: when the main model is busy, rate-limited or hangs, ask a second model
straight away instead of waiting out back-off on the first.

Per call: the main model gets GEMINI_MODEL_TIMEOUT_S (default 25 s); on a transient failure (429, 5xx, dropped
connection, timeout) or unparseable output, the backup model gets the same. The pair counts
as ONE attempt for RateLimited's back-off, and it is retried only if at least one of the two
failed transiently. A non-transient failure of the main model (bad request, no API key) is
raised at once without trying the backup.
"""
import asyncio
import logging
from collections.abc import Awaitable, Callable

from vte.llm.base import LLMUnavailable, RetryableLLMError, UnparseableOutput, WaitReason
from vte.llm.schemas import DocumentInput, Extraction, WrittenMessage

log = logging.getLogger(__name__)

# RateLimited's per-attempt bound covers both calls plus this margin (see pair_timeout_s).
PAIR_MARGIN_S = 10


def _reason(e: Exception) -> WaitReason:
    return "timeout" if isinstance(e, TimeoutError) else e.reason


def _combined(reasons: list[WaitReason]) -> WaitReason:
    """Both rate-limited -> rate_limit; both timed out -> timeout; otherwise server_busy."""
    return reasons[0] if len(set(reasons)) == 1 else "server_busy"


def _short(e: Exception) -> str:
    text = f"{type(e).__name__}: {e}"
    return text if len(text) <= 160 else text[:157] + "..."


def _name(provider) -> str:
    return getattr(provider, "model", type(provider).__name__)


class FallbackProvider:
    def __init__(self, primary, backup, timeout_s: float | None = None):
        self.primary = primary
        self.backup = backup
        if timeout_s is None:
            from vte.config import get_settings

            timeout_s = get_settings().gemini_model_timeout_s
        self.timeout_s = timeout_s
        self._answered: dict[str, str] = {}

    @property
    def pair_timeout_s(self) -> float:
        """Longest one attempt (main model, then backup) can take, plus a margin."""
        return 2 * self.timeout_s + PAIR_MARGIN_S

    async def _try(self, provider, fn: Callable[[object], Awaitable]):
        async with asyncio.timeout(self.timeout_s):
            return await fn(provider)

    async def _call(self, fn: Callable[[object], Awaitable], what: str):
        main, backup = _name(self.primary), _name(self.backup)
        try:
            return main, await self._try(self.primary, fn)
        except (RetryableLLMError, TimeoutError, UnparseableOutput) as e:
            first = e
        log.info("%s: %s failed (%s); asking backup model %s", what, main, _short(first), backup)
        transient = [] if isinstance(first, UnparseableOutput) else [_reason(first)]
        try:
            return backup, await self._try(self.backup, fn)
        except (RetryableLLMError, TimeoutError) as e:
            transient.append(_reason(e))
            second: Exception = e
        except Exception as e:  # noqa: BLE001 -- unparseable, bad request, ...: not transient
            second = e
        if transient:
            raise RetryableLLMError(
                f"{main}: {first!r}; {backup}: {second!r}", reason=_combined(transient)
            ) from second
        raise LLMUnavailable(f"{main}: {first!r}; {backup}: {second!r}") from second

    async def extract(self, doc: DocumentInput) -> Extraction:
        model, result = await self._call(lambda p: p.extract(doc), f"document {doc.sha256[:12]}")
        if model != _name(self.primary):
            log.info("document %s read by backup model %s", doc.sha256[:12], model)
        self._answered[doc.sha256] = model
        return result

    def answered_by(self, sha256: str) -> str | None:
        return self._answered.get(sha256)

    async def write_message(self, prompt: str) -> WrittenMessage:
        _, result = await self._call(lambda p: p.write_message(prompt), "message")
        return result
