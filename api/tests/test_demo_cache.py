"""Recorded demo cache: replay pacing, honest replay flags, and the six demo scenarios offline."""
import asyncio
import json
from datetime import date

import httpx
import pytest

from vte.config import get_settings
from vte.llm.cache import CachedProvider, extract_cache_path
from vte.llm.schemas import DocumentInput, ExtractedField, Extraction
from vte.main import create_app
from vte.models import DocType
from vte.workflow import runner

AS_OF = "2026-11-27"


def _doc(sha="abc"):
    return DocumentInput(sha256=sha, mime="application/pdf", content=b"x")


def _ext(pan="ABCDE1234F"):
    return Extraction(doc_type=DocType.PAN_CARD,
                      fields={"pan": ExtractedField(value=pan, confidence=0.9)})


class Inner:
    model = "inner-model"

    def __init__(self):
        self.calls = 0

    async def extract(self, doc):
        self.calls += 1
        return _ext()

    async def write_message(self, prompt):
        raise NotImplementedError

    def answered_by(self, sha256):
        return self.model


@pytest.fixture
def sleeps(monkeypatch):
    seen = []
    real_sleep = asyncio.sleep

    async def fake_sleep(s):
        if s > 0:
            seen.append(s)
        await real_sleep(0)

    monkeypatch.setattr("vte.llm.cache.asyncio.sleep", fake_sleep)
    return seen


async def test_hit_waits_replay_delay_and_is_marked_replayed(tmp_path, sleeps):
    await CachedProvider(Inner(), mode="record", cache_dir=tmp_path).extract(_doc("abc"))
    assert extract_cache_path("abc", tmp_path).is_file()

    inner = Inner()
    on = CachedProvider(inner, mode="on", cache_dir=tmp_path, replay_delay_ms=1500)
    assert await on.extract(_doc("abc")) == _ext()
    assert sleeps == [1.5] and inner.calls == 0
    assert on.was_replayed("abc") is True
    assert on.answered_by("abc") is None  # a replay names no live model

    await on.extract(_doc("zzz"))  # miss: read live, no extra delay
    assert sleeps == [1.5] and inner.calls == 1
    assert on.was_replayed("zzz") is False
    assert on.answered_by("zzz") == "inner-model"
    assert on.was_replayed("never-read") is False


async def test_record_and_off_never_replay(tmp_path, sleeps):
    rec = CachedProvider(Inner(), mode="record", cache_dir=tmp_path, replay_delay_ms=1500)
    await rec.extract(_doc("abc"))
    await rec.extract(_doc("abc"))  # record mode always reads live
    assert rec.was_replayed("abc") is False
    off = CachedProvider(Inner(), mode="off", cache_dir=tmp_path, replay_delay_ms=1500)
    await off.extract(_doc("abc"))
    assert off.was_replayed("abc") is False and sleeps == []


async def test_inner_without_answered_by_reports_no_model(tmp_path):
    class Bare:
        async def extract(self, doc):
            return _ext()

    p = CachedProvider(Bare(), mode="on", cache_dir=tmp_path)
    await p.extract(_doc("abc"))
    assert p.answered_by("abc") is None


def test_recorder_compare_reports_disagreements_only():
    from scripts.record_demo_cache import compare

    truth = Extraction(doc_type=DocType.GST_CERTIFICATE, fields={
        "gstin": ExtractedField(value="27BSICS4822J1Z1", confidence=0.95),
        "legal_name": ExtractedField(value="Sahyadri Spices Private Limited", confidence=0.95),
        "address": ExtractedField(value="Gat No 112, Chakan MIDC, Pune", confidence=0.95),
        "registration_date": ExtractedField(value="16/04/2019", confidence=0.95),
        "trade_name": ExtractedField(value="Sahyadri Spices", confidence=0.95),
    })
    got = Extraction(doc_type=DocType.GST_CERTIFICATE, fields={
        "gstin": ExtractedField(value="27 bsics 4822 j1z1", confidence=0.9),
        "legal_name": ExtractedField(value="SAHYADRI SPICES PRIVATE LIMITED", confidence=0.9),
        "address": ExtractedField(value="Gat No 112, Chakan MIDC, Pune, 410501", confidence=0.9),
        "registration_date": ExtractedField(value="2019-04-16", confidence=0.9),
        "pincode": ExtractedField(value="410501", confidence=0.9),
    })
    result = compare(truth, got)
    assert result.disagreements == [
        "pincode: truth None, read '410501'",
        "trade_name: truth 'Sahyadri Spices', read None",
    ]
    assert result.equivalent == [  # differs as text, but the rules' own matcher accepts it
        ("address: truth 'Gat No 112, Chakan MIDC, Pune', "
         "read 'Gat No 112, Chakan MIDC, Pune, 410501'")]
    dated = compare(truth, got.model_copy(update={"issued_on": date(2019, 4, 16)}))
    assert dated.unused == ["issued_on: truth None, read 2019-04-16"]
    assert dated.disagreements == result.disagreements  # no rule reads issued_on
    wrong_type = compare(truth, got.model_copy(update={"doc_type": DocType.PAN_CARD}))
    assert wrong_type.disagreements[0] == "doc_type: truth GST_CERTIFICATE, read PAN_CARD"


def test_recorder_covers_every_demo_document_and_nothing_is_missing():
    from scripts.record_demo_cache import DEMO_SCENARIOS, demo_documents, missing_from_cache

    docs = demo_documents(DEMO_SCENARIOS)
    assert {d.scenario for d in docs} == {"HP", "E1", "E2A", "E2B", "E3", "E4"}
    assert any(d.path.parent.name == "reply" for d in docs)  # E3's portal reply
    assert len(docs) == 24
    assert missing_from_cache(docs) == []


# -- the six demo scenarios with no API key, replayed from the committed cache --------------


@pytest.fixture
def offline(monkeypatch):
    monkeypatch.setenv("LLM_PROVIDER", "gemini")
    monkeypatch.setenv("GEMINI_API_KEY", "")
    monkeypatch.setenv("DEMO_CACHE", "on")
    monkeypatch.setenv("DEMO_CACHE_REPLAY_DELAY_MS", "0")
    get_settings.cache_clear()
    yield
    monkeypatch.undo()
    get_settings.cache_clear()


@pytest.fixture
async def api(offline, pg, neo):  # neo: empties demo__test; the lifespan reseeds it
    app = create_app()
    async with app.router.lifespan_context(app):
        transport = httpx.ASGITransport(app=app)
        async with httpx.AsyncClient(transport=transport, base_url="http://test") as client:
            yield client


@pytest.mark.parametrize("scenario, expected", [
    ("HP", "APPROVED"), ("E1", "REJECTED"), ("E2A", "APPROVED"), ("E2B", "PENDING_VENDOR"),
    ("E3", "PENDING_VENDOR"),
])  # E4 needs the integrity stage (Task 26); its documents are recorded already
async def test_demo_scenarios_run_offline_with_cache(api, pg, scenario, expected):
    assert get_settings().llm_provider == "gemini" and not get_settings().gemini_api_key
    resp = await api.post(f"/api/demo/scenarios/{scenario}/run", params={"as_of": AS_OF})
    assert resp.status_code == 202, resp.text
    run_id = resp.json()["run_id"]
    await runner.wait_idle(run_id)

    detail = (await api.get(f"/api/runs/{run_id}")).json()
    assert detail["status"] == expected, {
        k: c["summary"] for k, c in detail["checks"].items() if c["outcome"] != "ok"}
    async with pg.connection() as conn:
        cur = await conn.execute(
            "SELECT payload FROM run_events WHERE run_id = %s AND type = 'document_read' "
            "ORDER BY id", (run_id,))
        reads = [r[0] for r in await cur.fetchall()]
    assert reads and len(reads) == len(detail["documents"])
    assert all(p["replayed"] is True for p in reads), reads
    assert all(p["note"] != "llm_unavailable" for p in reads), reads
    assert all(p["model"] is None for p in reads)


async def test_corrupt_cache_file_is_logged_and_read_live(tmp_path, caplog):
    extract_cache_path("abc", tmp_path).write_text("{not json", encoding="utf-8")
    inner = Inner()
    with caplog.at_level("WARNING", logger="vte.llm.cache"):
        await CachedProvider(inner, mode="on", cache_dir=tmp_path).extract(_doc("abc"))
    assert inner.calls == 1
    assert any("could not be used" in r.message and r.levelname == "WARNING"
               for r in caplog.records)


async def test_failed_record_keeps_the_existing_recording(tmp_path):
    from vte.llm.base import LLMUnavailable

    await CachedProvider(Inner(), mode="record", cache_dir=tmp_path).extract(_doc("abc"))
    before = extract_cache_path("abc", tmp_path).read_text(encoding="utf-8")

    class Down:
        async def extract(self, doc):
            raise LLMUnavailable("busy")

    with pytest.raises(LLMUnavailable):
        await CachedProvider(Down(), mode="record", cache_dir=tmp_path).extract(_doc("abc"))
    assert extract_cache_path("abc", tmp_path).read_text(encoding="utf-8") == before


def test_recorder_manifest_is_written_atomically(tmp_path, monkeypatch):
    import scripts.record_demo_cache as rec

    target = tmp_path / "recordings.json"
    rec.write_manifest({"b": {"model": "m"}, "a": {"model": "n"}}, target)
    assert list(json.loads(target.read_text("utf-8"))) == ["a", "b"]  # sorted
    assert [p.name for p in tmp_path.iterdir()] == ["recordings.json"]  # no temp left behind

    def boom(*a, **k):
        raise OSError("disk full")

    monkeypatch.setattr(rec.os, "replace", boom)
    with pytest.raises(OSError):
        rec.write_manifest({"c": {}}, target)
    assert list(json.loads(target.read_text("utf-8"))) == ["a", "b"]  # old file intact
    assert [p.name for p in tmp_path.iterdir()] == ["recordings.json"]


async def test_fill_mode_replays_hits_and_records_misses(tmp_path, sleeps):
    class MsgInner(Inner):
        async def write_message(self, prompt):
            self.calls += 1
            from vte.llm.schemas import WrittenMessage
            return WrittenMessage(subject="s", body=f"body for {prompt}")

    inner = MsgInner()
    fill = CachedProvider(inner, mode="fill", cache_dir=tmp_path, replay_delay_ms=10)
    first = await fill.write_message("p1")  # miss: live call, written
    assert inner.calls == 1 and sleeps == []
    again = await fill.write_message("p1")  # hit: replayed, no call
    assert again == first and inner.calls == 1 and sleeps == [0.01]
    await fill.extract(_doc("zzz"))
    assert inner.calls == 2 and not fill.was_replayed("zzz")
    await fill.extract(_doc("zzz"))
    assert inner.calls == 2 and fill.was_replayed("zzz")
    # an "on" provider over the same directory now hits both
    on = CachedProvider(MsgInner(), mode="on", cache_dir=tmp_path)
    assert await on.write_message("p1") == first


def test_fill_is_a_valid_demo_cache_setting(monkeypatch):
    from vte.config import Settings
    monkeypatch.setenv("DEMO_CACHE", "fill")
    assert Settings().demo_cache == "fill"
