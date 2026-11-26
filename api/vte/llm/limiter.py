import asyncio
from collections.abc import Awaitable, Callable

from vte.llm.base import LLMProvider, LLMUnavailable, RetryableLLMError
from vte.llm.schemas import DocumentInput, Extraction, WrittenMessage

CALL_TIMEOUT_S = 60
BACKOFF_S = (2, 4, 8, 16)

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
        on_wait: Callable[[float], Awaitable[None]] | None = None,
    ):
        self._inner = inner
        self._on_wait = on_wait

    async def _call(self, fn: Callable[[], Awaitable]):
        async with _get_semaphore():
            for attempt in range(len(BACKOFF_S) + 1):
                try:
                    async with asyncio.timeout(CALL_TIMEOUT_S):
                        return await fn()
                except (RetryableLLMError, TimeoutError) as e:
                    if attempt == len(BACKOFF_S):
                        raise LLMUnavailable(f"LLM unavailable after retries: {e!r}") from e
                    delay = BACKOFF_S[attempt]
                    if self._on_wait is not None:
                        await self._on_wait(delay)
                    await asyncio.sleep(delay)
                except LLMUnavailable:
                    raise
                except Exception as e:
                    raise LLMUnavailable(f"LLM call failed: {e!r}") from e

    async def extract(self, doc: DocumentInput) -> Extraction:
        return await self._call(lambda: self._inner.extract(doc))

    async def write_message(self, prompt: str) -> WrittenMessage:
        return await self._call(lambda: self._inner.write_message(prompt))
