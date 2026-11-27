import json
import logging
from collections.abc import Awaitable, Callable
from functools import lru_cache
from pathlib import Path

from vte.config import get_settings
from vte.llm.base import LLMProvider
from vte.llm.cache import CachedProvider
from vte.llm.fake import FakeProvider
from vte.llm.limiter import RateLimited
from vte.llm.schemas import Extraction

__all__ = ["get_provider", "load_truth_index"]

log = logging.getLogger(__name__)

TRUTH_INDEX_PATH = Path(__file__).resolve().parents[2] / "synth_out" / "truth_index.json"


@lru_cache
def load_truth_index(path: Path = TRUTH_INDEX_PATH) -> dict[str, Extraction]:
    """{sha256: Extraction} from the synthetic build; read once per process."""
    if not path.is_file():
        log.warning("truth index %s not found; fake provider will read nothing", path)
        return {}
    raw = json.loads(path.read_text(encoding="utf-8"))
    return {sha: Extraction.model_validate(ext) for sha, ext in raw.items()}


def get_provider(
    on_wait: Callable[[float], Awaitable[None]] | None = None,
) -> LLMProvider:
    settings = get_settings()
    if settings.llm_provider == "gemini":
        from vte.llm.gemini import GeminiProvider

        inner: LLMProvider = GeminiProvider()
    else:
        inner = FakeProvider(load_truth_index())
    return CachedProvider(RateLimited(inner, on_wait=on_wait), mode=settings.demo_cache)
