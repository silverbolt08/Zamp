import asyncio
from collections.abc import Awaitable, Callable

from vte.llm.base import LLMProvider, LLMUnavailable, RetryableLLMError, WaitReason
from vte.llm.schemas import DocumentInput, Extraction, WrittenMessage

# Outer bound per attempt, and its floor. With a backup model one attempt is the main model then
# the backup (GEMINI_MODEL_TIMEOUT_S = t each, see fallback.py); the bound becomes
# max(60, 2t + 10) so it only catches a hang outside those two calls.
# Worst case per document: 5 attempts x 2t + 30 s back-off = 280 s at t = 25 (bounded by
# 5 x max(60, 2t + 10) + 30 in any case); 5 x 60 s + 30 s = 330 s without a backup model.
CALL_TIMEOUT_S = 60
BACKOFF_S = (2, 4, 8, 16)

OnWait = Callable[[float, WaitReason], Awaitable[None]]

# One semaphore app-wide, created lazily per running event loop.
_semaphore: asyncio.Semaphore | None = None
_semaphore_loop: asyncio.AbstractEventLoop | None = None


def _get_semaphore() -> asyncio.Semaphore:
    global _semaphore, _semaphore_loop
    loop = asyncio.get_running_loop()
    if _semaphore is None or _semaphore_loop is not loop:
        _semaphore = asyncio.Semaphore(1)
        _semaphore_loop = loop
    return _semaphore


class RateLimited:
    def __init__(
        self,
        inner: LLMProvider,
        on_wait: OnWait | None = None,
    ):
        self._inner = inner
        self._on_wait = on_wait
        self.timeout_s = max(CALL_TIMEOUT_S, getattr(inner, "pair_timeout_s", 0))

    async def _call(self, fn: Callable[[], Awaitable]):
        async with _get_semaphore():
            for attempt in range(len(BACKOFF_S) + 1):
                try:
                    async with asyncio.timeout(self.timeout_s):
                        return await fn()
                except (RetryableLLMError, TimeoutError) as e:
                    if attempt == len(BACKOFF_S):
                        raise LLMUnavailable(f"LLM unavailable after retries: {e!r}") from e
                    delay = BACKOFF_S[attempt]
                    reason = "timeout" if isinstance(e, TimeoutError) else e.reason
                    if self._on_wait is not None:
                        await self._on_wait(delay, reason)
                    await asyncio.sleep(delay)
                except LLMUnavailable:
                    raise
                except Exception as e:
                    raise LLMUnavailable(f"LLM call failed: {e!r}") from e

    async def extract(self, doc: DocumentInput) -> Extraction:
        return await self._call(lambda: self._inner.extract(doc))

    async def write_message(self, prompt: str) -> WrittenMessage:
        return await self._call(lambda: self._inner.write_message(prompt))

    def answered_by(self, sha256: str) -> str | None:
        """The model that read this document (None if unknown, e.g. the fake reader)."""
        inner = getattr(self._inner, "answered_by", None)
        return inner(sha256) if inner is not None else None
