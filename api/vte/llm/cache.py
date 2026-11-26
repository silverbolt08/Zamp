import hashlib
import os
import tempfile
from pathlib import Path
from typing import Literal

from pydantic import BaseModel, ValidationError

from vte.llm.base import LLMProvider
from vte.llm.prompts import PROMPT_VERSION
from vte.llm.schemas import DocumentInput, Extraction, WrittenMessage

DEFAULT_CACHE_DIR = Path(__file__).resolve().parent.parent / "data" / "llm_cache"


def _key(kind: str, ident: str) -> str:
    return hashlib.sha256((PROMPT_VERSION + kind + ident).encode()).hexdigest()


class CachedProvider:
    def __init__(
        self,
        inner: LLMProvider,
        mode: Literal["off", "on", "record"] = "on",
        cache_dir: Path | None = None,
    ):
        self._inner = inner
        self._mode = mode
        self._dir = Path(cache_dir) if cache_dir is not None else DEFAULT_CACHE_DIR

    def _read(self, key: str, model: type[BaseModel]):
        path = self._dir / f"{key}.json"
        if not path.is_file():
            return None
        try:
            return model.model_validate_json(path.read_text(encoding="utf-8"))
        except (ValidationError, OSError):
            return None

    def _write(self, key: str, value: BaseModel) -> None:
        self._dir.mkdir(parents=True, exist_ok=True)
        fd, tmp = tempfile.mkstemp(dir=self._dir, suffix=".tmp")
        try:
            with os.fdopen(fd, "w", encoding="utf-8") as f:
                f.write(value.model_dump_json(indent=2))
            os.replace(tmp, self._dir / f"{key}.json")
        except BaseException:
            Path(tmp).unlink(missing_ok=True)
            raise

    async def _cached(self, key: str, model: type[BaseModel], call):
        if self._mode == "on":
            hit = self._read(key, model)
            if hit is not None:
                return hit
        result = await call()
        if self._mode == "record":
            self._write(key, result)
        return result

    async def extract(self, doc: DocumentInput) -> Extraction:
        return await self._cached(
            _key("extract", doc.sha256), Extraction, lambda: self._inner.extract(doc)
        )

    async def write_message(self, prompt: str) -> WrittenMessage:
        return await self._cached(
            _key("write_message", prompt),
            WrittenMessage,
            lambda: self._inner.write_message(prompt),
        )
