import asyncio
from datetime import date

import pytest

from vte.llm.base import LLMUnavailable, RetryableLLMError
from vte.llm.cache import CachedProvider
from vte.llm.fake import FakeProvider
from vte.llm.limiter import RateLimited
from vte.llm.schemas import DocumentInput, ExtractedField, Extraction, WrittenMessage
from vte.models import DocType


def _doc(sha="abc"):
    return DocumentInput(sha256=sha, mime="application/pdf", content=b"x")


def _ext():
    return Extraction(
        doc_type=DocType.PAN_CARD,
        fields={"pan": ExtractedField(value="ABCDE1234F", confidence=0.9)},
        issued_on=date(2020, 1, 1),
        raw_notes=None,
    )


class _Inner:
    def __init__(self, fail_times=0, exc=RetryableLLMError):
        self.calls = 0
        self.fail_times = fail_times
        self.exc = exc
        self.active = 0
        self.max_active = 0

    async def extract(self, doc):
        self.calls += 1
        self.active += 1
        self.max_active = max(self.max_active, self.active)
        try:
            await asyncio.sleep(0)
            await asyncio.sleep(0)
            if self.calls <= self.fail_times:
                raise self.exc("boom")
            return _ext()
        finally:
            self.active -= 1

    async def write_message(self, prompt):
        self.calls += 1
        if self.calls <= self.fail_times:
            raise self.exc("boom")
        return WrittenMessage(subject="s", body=prompt)


@pytest.fixture
def waits(monkeypatch):
    sleeps = []
    real_sleep = asyncio.sleep

    async def fake_sleep(s):
        if s >= 1:
            sleeps.append(s)
        await real_sleep(0)

    monkeypatch.setattr("vte.llm.limiter.asyncio.sleep", fake_sleep)
    return sleeps


async def test_fake_returns_truth_by_sha():
    p = FakeProvider({"abc": _ext()})
    assert (await p.extract(_doc("abc"))).doc_type == DocType.PAN_CARD
    unknown = await p.extract(_doc("zzz"))
    assert unknown.doc_type == DocType.UNKNOWN and unknown.fields == {}


async def test_rate_limited_retries_then_succeeds(waits):
    seen = []

    async def on_wait(s, reason):
        seen.append(s)

    inner = _Inner(fail_times=2)
    out = await RateLimited(inner, on_wait=on_wait).extract(_doc())
    assert out.doc_type == DocType.PAN_CARD
    assert seen == [2, 4]
    assert inner.calls == 3


async def test_rate_limited_gives_up_with_llm_unavailable(waits):
    inner = _Inner(fail_times=100)
    with pytest.raises(LLMUnavailable):
        await RateLimited(inner).extract(_doc())
    assert inner.calls == 5
    assert waits == [2, 4, 8, 16]


async def test_rate_limited_non_retryable_fails_immediately(waits):
    inner = _Inner(fail_times=100, exc=ValueError)
    with pytest.raises(LLMUnavailable):
        await RateLimited(inner).extract(_doc())
    assert inner.calls == 1


async def test_rate_limited_serialises_calls():
    inner = _Inner()
    a, b = RateLimited(inner), RateLimited(inner)
    await asyncio.gather(a.extract(_doc()), b.extract(_doc()), a.write_message("p"))
    assert inner.max_active == 1


async def test_cache_record_then_on_replays_without_inner(tmp_path):
    rec = CachedProvider(_Inner(), mode="record", cache_dir=tmp_path)
    first = await rec.extract(_doc())
    msg = await rec.write_message("hello")
    assert len(list(tmp_path.glob("*.json"))) == 2

    on = CachedProvider(_Inner(fail_times=100, exc=ValueError), mode="on", cache_dir=tmp_path)
    assert await on.extract(_doc()) == first
    assert await on.write_message("hello") == msg


async def test_cache_on_miss_calls_inner_without_writing(tmp_path):
    inner = _Inner()
    on = CachedProvider(inner, mode="on", cache_dir=tmp_path)
    await on.extract(_doc())
    assert inner.calls == 1 and not list(tmp_path.glob("*.json"))


async def test_cache_off_ignores_cache(tmp_path):
    await CachedProvider(_Inner(), mode="record", cache_dir=tmp_path).extract(_doc())
    inner = _Inner()
    await CachedProvider(inner, mode="off", cache_dir=tmp_path).extract(_doc())
    assert inner.calls == 1
