"""Demo cache: genuine Gemini readings of the demo documents, recorded once and replayed.

Keys are sha256(PROMPT_VERSION + kind + ident); for documents ident is the document's
sha256. Files are pretty JSON dumps of the result model under vte/data/llm_cache/.
Modes: `on` replays a recording and calls the live reader on a miss; `record` always calls
live and writes; `fill` replays a hit and, on a miss, calls live and writes the result (how
vendor messages are recorded: run the demo scenarios with DEMO_CACHE=fill); `off` never reads
or writes. A replay waits `replay_delay_ms` so per-document progress still visibly ticks in the demo,
and is reported through `was_replayed()` so staff can see it was a recorded reading.
"""
import asyncio
import hashlib
import logging
import os
import tempfile
from pathlib import Path
from typing import Literal

from pydantic import BaseModel, ValidationError

from vte.llm.base import LLMProvider
from vte.llm.prompts import MESSAGE_PROMPT_VERSION, PROMPT_VERSION
from vte.llm.schemas import DocumentInput, Extraction, WrittenMessage

log = logging.getLogger(__name__)

DEFAULT_CACHE_DIR = Path(__file__).resolve().parent.parent / "data" / "llm_cache"


def _key(kind: str, ident: str) -> str:
    """Extraction keys depend on PROMPT_VERSION only. Message keys have their own version
    (R32), so rewording the message prompt never invalidates the recorded document readings."""
    version = MESSAGE_PROMPT_VERSION if kind == "write_message" else PROMPT_VERSION
    return hashlib.sha256((version + kind + ident).encode()).hexdigest()


def extract_cache_path(sha256: str, cache_dir: Path | None = None) -> Path:
    """Where the recorded reading of the document with this content hash lives."""
    return Path(cache_dir or DEFAULT_CACHE_DIR) / f"{_key('extract', sha256)}.json"


class CachedProvider:
    def __init__(
        self,
        inner: LLMProvider,
        mode: Literal["off", "on", "record", "fill"] = "on",
        cache_dir: Path | None = None,
        replay_delay_ms: int = 0,
    ):
        self._inner = inner
        self._mode = mode
        self._dir = Path(cache_dir) if cache_dir is not None else DEFAULT_CACHE_DIR
        self._delay_s = max(0, replay_delay_ms) / 1000
        self._replayed: set[str] = set()

    def _read(self, key: str, model: type[BaseModel]):
        path = self._dir / f"{key}.json"
        if not path.is_file():
            return None
        try:
            return model.model_validate_json(path.read_text(encoding="utf-8"))
        except (ValidationError, OSError) as e:
            # Not fatal (the document is read live instead), but a demo with no key would
            # silently fall to staff review, so say which file.
            log.warning("demo cache file %s could not be used (%s); reading live",
                        path, type(e).__name__)
            return None

    def _write(self, key: str, value: BaseModel) -> None:
        self._dir.mkdir(parents=True, exist_ok=True)
        fd, tmp = tempfile.mkstemp(dir=self._dir, suffix=".tmp")
        try:
            with os.fdopen(fd, "w", encoding="utf-8", newline="\n") as f:
                f.write(value.model_dump_json(indent=2) + "\n")
            os.replace(tmp, self._dir / f"{key}.json")
        except BaseException:
            Path(tmp).unlink(missing_ok=True)
            raise

    async def _cached(self, key: str, model: type[BaseModel], call):
        """(result, replayed). on/fill replay a hit; record/fill write what a live call returns."""
        if self._mode in ("on", "fill"):
            hit = self._read(key, model)
            if hit is not None:
                if self._delay_s:
                    await asyncio.sleep(self._delay_s)
                return hit, True
        result = await call()
        if self._mode in ("record", "fill"):
            self._write(key, result)
        return result, False

    async def extract(self, doc: DocumentInput) -> Extraction:
        result, replayed = await self._cached(
            _key("extract", doc.sha256), Extraction, lambda: self._inner.extract(doc)
        )
        if replayed:
            self._replayed.add(doc.sha256)
        else:
            self._replayed.discard(doc.sha256)
        return result

    def was_replayed(self, sha256: str) -> bool:
        """True if the last reading of this document came from the recorded cache."""
        return sha256 in self._replayed

    def answered_by(self, sha256: str) -> str | None:
        """The live model that read this document; None for a replay or the fake reader."""
        if sha256 in self._replayed:
            return None
        inner = getattr(self._inner, "answered_by", None)
        return inner(sha256) if inner is not None else None

    async def write_message(self, prompt: str) -> WrittenMessage:
        result, _ = await self._cached(
            _key("write_message", prompt),
            WrittenMessage,
            lambda: self._inner.write_message(prompt),
        )
        return result
