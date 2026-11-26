from collections.abc import Awaitable, Callable

from vte.config import get_settings
from vte.llm.base import LLMProvider
from vte.llm.cache import CachedProvider
from vte.llm.fake import FakeProvider
from vte.llm.limiter import RateLimited


__all__ = ["get_provider"]


def get_provider(
    on_wait: Callable[[float], Awaitable[None]] | None = None,
) -> LLMProvider:
    settings = get_settings()
    if settings.llm_provider == "gemini":
        from vte.llm.gemini import GeminiProvider

        inner: LLMProvider = GeminiProvider()
    else:
        inner = FakeProvider({})  # Task 15 loads the real truth index
    return CachedProvider(RateLimited(inner, on_wait=on_wait), mode=settings.demo_cache)
