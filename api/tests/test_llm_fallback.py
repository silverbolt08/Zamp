"""Backup Gemini model, error reasons and the lazy client. Fake inner providers, no network."""
import asyncio

import httpx
import pytest
from google.genai import errors

from vte.config import get_settings
from vte.llm import get_provider
from vte.llm.base import LLMUnavailable, RetryableLLMError, UnparseableOutput
from vte.llm.fallback import FallbackProvider
from vte.llm.gemini import GeminiProvider, _map_error
from vte.llm.limiter import RateLimited
from vte.llm.schemas import DocumentInput, ExtractedField, Extraction
from vte.models import DocType

_REAL_SLEEP = asyncio.sleep  # the waits fixture patches asyncio.sleep itself


def _doc(sha="abc"):
    return DocumentInput(sha256=sha, mime="application/pdf", content=b"x")


def _ext():
    return Extraction(doc_type=DocType.PAN_CARD,
                      fields={"pan": ExtractedField(value="ABCDE1234F", confidence=0.9)})


def _busy():
    return RetryableLLMError("Gemini 503", reason="server_busy")


def _limited():
    return RetryableLLMError("Gemini 429", reason="rate_limit")


class Model:
    """A fake model: raises the queued failures in order, then answers."""

    def __init__(self, model, failures=(), hang_s=None):
        self.model = model
        self.failures = list(failures)
        self.hang_s = hang_s
        self.calls = 0

    async def extract(self, doc):
        self.calls += 1
        if self.hang_s is not None and self.calls == 1:
            await _REAL_SLEEP(self.hang_s)
        if self.failures:
            raise self.failures.pop(0)
        return _ext()

    async def write_message(self, prompt):
        raise NotImplementedError


@pytest.fixture
def waits(monkeypatch):
    """Back-off sleeps in the limiter, recorded instead of slept."""
    sleeps = []
    real_sleep = asyncio.sleep

    async def fake_sleep(s):
        if s > 0:
            sleeps.append(s)
        await real_sleep(0)

    monkeypatch.setattr("vte.llm.limiter.asyncio.sleep", fake_sleep)
    return sleeps


def _limited_pair(primary, backup, seen, timeout_s=25):
    async def on_wait(seconds, reason):
        seen.append((seconds, reason))

    return RateLimited(FallbackProvider(primary, backup, timeout_s=timeout_s), on_wait=on_wait)


async def test_primary_busy_backup_answers_without_backoff(waits):
    primary, backup, seen = Model("main", [_busy()]), Model("backup"), []
    provider = _limited_pair(primary, backup, seen)
    assert (await provider.extract(_doc())).doc_type == DocType.PAN_CARD
    assert (primary.calls, backup.calls) == (1, 1)
    assert waits == [] and seen == []
    assert provider.answered_by("abc") == "backup"


async def test_primary_answers_backup_not_called(waits):
    primary, backup, seen = Model("main"), Model("backup"), []
    provider = _limited_pair(primary, backup, seen)
    await provider.extract(_doc())
    assert backup.calls == 0 and provider.answered_by("abc") == "main"


async def test_primary_timeout_falls_back(waits):
    primary, backup, seen = Model("main", hang_s=5), Model("backup"), []
    provider = _limited_pair(primary, backup, seen, timeout_s=0.05)
    await provider.extract(_doc())
    assert (primary.calls, backup.calls) == (1, 1)
    assert waits == [] and seen == []
    assert provider.answered_by("abc") == "backup"


async def test_both_busy_one_backoff_then_success(waits):
    primary, backup, seen = Model("main", [_busy()]), Model("backup", [_busy()]), []
    provider = _limited_pair(primary, backup, seen)
    await provider.extract(_doc())
    assert seen == [(2, "server_busy")] and waits == [2]
    assert (primary.calls, backup.calls) == (2, 1)
    assert provider.answered_by("abc") == "main"


async def test_both_rate_limited_reason_rate_limit(waits):
    primary, backup, seen = Model("main", [_limited()]), Model("backup", [_limited()]), []
    await _limited_pair(primary, backup, seen).extract(_doc())
    assert seen == [(2, "rate_limit")]


async def test_both_time_out_reason_timeout(waits):
    primary, backup, seen = Model("main", hang_s=5), Model("backup", hang_s=5), []
    await _limited_pair(primary, backup, seen, timeout_s=0.05).extract(_doc())
    assert seen == [(2, "timeout")]


async def test_mixed_failures_reason_server_busy(waits):
    primary, backup, seen = Model("main", [_limited()]), Model("backup", [_busy()]), []
    await _limited_pair(primary, backup, seen).extract(_doc())
    assert seen == [(2, "server_busy")]


async def test_without_backup_429_waits_with_reason_rate_limit(waits):
    seen = []

    async def on_wait(seconds, reason):
        seen.append((seconds, reason))

    primary = Model("main", [_limited(), _limited()])
    provider = RateLimited(primary, on_wait=on_wait)  # no backup model configured
    await provider.extract(_doc())
    assert seen == [(2, "rate_limit"), (4, "rate_limit")] and primary.calls == 3


async def test_without_backup_keeps_old_60s_timeout(waits, monkeypatch):
    """No backup configured: get_provider does not add the 25 s per-model bound."""
    monkeypatch.setenv("LLM_PROVIDER", "gemini")
    monkeypatch.setenv("GEMINI_API_KEY", "")
    monkeypatch.setenv("GEMINI_FALLBACK_MODEL", "")
    monkeypatch.setenv("DEMO_CACHE", "off")
    get_settings.cache_clear()
    try:
        provider = get_provider()
        assert isinstance(provider._inner._inner, GeminiProvider)
    finally:
        get_settings.cache_clear()


async def test_with_backup_get_provider_builds_the_pair(monkeypatch):
    monkeypatch.setenv("LLM_PROVIDER", "gemini")
    monkeypatch.setenv("GEMINI_API_KEY", "")
    monkeypatch.setenv("GEMINI_MODEL", "main-model")
    monkeypatch.setenv("GEMINI_FALLBACK_MODEL", "backup-model")
    get_settings.cache_clear()
    try:
        pair = get_provider()._inner._inner
        assert isinstance(pair, FallbackProvider)
        assert (pair.primary.model, pair.backup.model) == ("main-model", "backup-model")
    finally:
        get_settings.cache_clear()


async def test_both_busy_every_time_gives_up_after_retries(waits):
    primary = Model("main", [_busy()] * 5)
    backup = Model("backup", [_busy()] * 5)
    with pytest.raises(LLMUnavailable):
        await _limited_pair(primary, backup, []).extract(_doc())
    assert waits == [2, 4, 8, 16] and (primary.calls, backup.calls) == (5, 5)


async def test_no_key_raises_immediately_and_get_provider_does_not(waits, monkeypatch):
    monkeypatch.setenv("LLM_PROVIDER", "gemini")
    monkeypatch.setenv("GEMINI_API_KEY", "")
    monkeypatch.setenv("DEMO_CACHE", "off")
    get_settings.cache_clear()
    try:
        provider = get_provider()  # must not raise or touch the network
        with pytest.raises(LLMUnavailable, match="GEMINI_API_KEY is not set"):
            await provider.extract(_doc())
        assert waits == []
    finally:
        get_settings.cache_clear()


def test_gemini_provider_init_needs_no_key():
    p = GeminiProvider(api_key="", model="m")
    assert p.model == "m" and p._client is None


async def test_bad_request_from_primary_does_not_fall_back(waits):
    bad = errors.ClientError(400, {"error": {"code": 400, "message": "bad", "status": "INVALID"}})
    primary, backup, seen = Model("main", [bad]), Model("backup"), []
    with pytest.raises(LLMUnavailable):
        await _limited_pair(primary, backup, seen).extract(_doc())
    assert backup.calls == 0 and waits == [] and seen == []


async def test_no_key_from_primary_does_not_fall_back(waits):
    primary = Model("main", [LLMUnavailable("GEMINI_API_KEY is not set")])
    backup = Model("backup")
    with pytest.raises(LLMUnavailable):
        await _limited_pair(primary, backup, []).extract(_doc())
    assert backup.calls == 0 and waits == []


async def test_unparseable_primary_tries_backup_once(waits):
    primary = Model("main", [UnparseableOutput("no structured output")])
    backup, seen = Model("backup"), []
    provider = _limited_pair(primary, backup, seen)
    await provider.extract(_doc())
    assert backup.calls == 1 and provider.answered_by("abc") == "backup" and waits == []


async def test_unparseable_from_both_is_not_retried(waits):
    primary = Model("main", [UnparseableOutput("x")])
    backup = Model("backup", [UnparseableOutput("y")])
    with pytest.raises(LLMUnavailable):
        await _limited_pair(primary, backup, []).extract(_doc())
    assert (primary.calls, backup.calls) == (1, 1) and waits == []


async def test_busy_primary_then_unparseable_backup_is_retried(waits):
    primary = Model("main", [_busy()])
    backup, seen = Model("backup", [UnparseableOutput("y")]), []
    await _limited_pair(primary, backup, seen).extract(_doc())
    assert seen == [(2, "server_busy")] and primary.calls == 2


def test_gemini_errors_map_to_reasons():
    def api_error(code):
        cls = errors.ClientError if code < 500 else errors.ServerError
        return cls(code, {"error": {"code": code, "message": "m", "status": "S"}})

    assert _map_error(api_error(429)).reason == "rate_limit"
    assert _map_error(api_error(503)).reason == "server_busy"
    assert _map_error(api_error(500)).reason == "server_busy"
    assert not isinstance(_map_error(api_error(400)), RetryableLLMError)
    assert _map_error(httpx.ConnectError("refused")).reason == "server_busy"
    assert _map_error(httpx.RemoteProtocolError("dropped")).reason == "server_busy"
    assert _map_error(httpx.ReadTimeout("slow")).reason == "timeout"


def test_retryable_error_default_reason():
    assert RetryableLLMError("x").reason == "server_busy"


async def test_per_model_timeout_is_a_setting_and_outer_bound_covers_the_pair(monkeypatch):
    monkeypatch.setenv("LLM_PROVIDER", "gemini")
    monkeypatch.setenv("GEMINI_API_KEY", "")
    monkeypatch.setenv("GEMINI_MODEL_TIMEOUT_S", "40")
    monkeypatch.setenv("GEMINI_FALLBACK_MODEL", "backup-model")
    get_settings.cache_clear()
    try:
        limited = get_provider()._inner
        assert limited._inner.timeout_s == 40
        assert limited.timeout_s == 90  # 2 x 40 s + 10 s margin, above the 60 s floor
        monkeypatch.setenv("GEMINI_MODEL_TIMEOUT_S", "25")
        get_settings.cache_clear()
        assert get_provider()._inner.timeout_s == 60  # 2 x 25 + 10 = 60
        monkeypatch.setenv("GEMINI_FALLBACK_MODEL", "")
        get_settings.cache_clear()
        assert get_provider()._inner.timeout_s == 60  # one model: the old 60 s bound
    finally:
        get_settings.cache_clear()
