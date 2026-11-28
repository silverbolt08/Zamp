import json
import logging
from functools import lru_cache
from pathlib import Path

from vte.config import Settings, get_settings
from vte.llm.base import LLMProvider
from vte.llm.cache import CachedProvider
from vte.llm.fake import FakeProvider
from vte.llm.limiter import OnWait, RateLimited
from vte.llm.schemas import Extraction

__all__ = ["gemini_reader", "get_provider", "load_truth_index"]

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


def gemini_reader(settings: Settings | None = None) -> LLMProvider:
    """The configured Gemini model, paired with the backup model when one is set. Builds no
    client and needs no key until the first call."""
    from vte.llm.fallback import FallbackProvider
    from vte.llm.gemini import GeminiProvider

    settings = settings or get_settings()
    primary = GeminiProvider(model=settings.gemini_model)
    backup = settings.gemini_fallback_model
    if not backup or backup == settings.gemini_model:
        return primary
    return FallbackProvider(primary, GeminiProvider(model=backup),
                            timeout_s=settings.gemini_model_timeout_s)


def get_provider(on_wait: OnWait | None = None) -> LLMProvider:
    """Cache -> one-at-a-time limiter with back-off -> reader (Gemini or the fake)."""
    settings = get_settings()
    if settings.llm_provider == "gemini":
        inner = gemini_reader(settings)
    else:
        inner = FakeProvider(load_truth_index())
    return CachedProvider(RateLimited(inner, on_wait=on_wait), mode=settings.demo_cache,
                          replay_delay_ms=settings.demo_cache_replay_delay_ms)
