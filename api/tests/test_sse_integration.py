"""SSE run events: replay, reconnect, live streaming, through the ASGI app."""
import asyncio
import json

import httpx
import pytest

from vte.events import bus
from vte.llm import load_truth_index
from vte.llm.fake import FakeProvider
from vte.main import create_app
from vte.workflow import nodes, runner

AS_OF = "2026-11-27"


@pytest.fixture
async def api(pg, neo):  # neo: empties demo__test; the lifespan reseeds it
    app = create_app()
    async with app.router.lifespan_context(app):
        transport = httpx.ASGITransport(app=app)
        async with httpx.AsyncClient(transport=transport, base_url="http://test") as client:
            yield client


def parse_sse(text: str) -> list[dict]:
    """Frames as {id, event, data(dict)}; comment-only frames (pings) are skipped."""
    frames = []
    for block in text.replace("\r\n", "\n").split("\n\n"):
        frame: dict = {}
        for line in block.split("\n"):
            if not line or line.startswith(":"):
                continue
            key, _, value = line.partition(":")
            frame[key] = value.removeprefix(" ")
        if "data" in frame:
            frame["data"] = json.loads(frame["data"])
            frames.append(frame)
    return frames


async def _hp_run(api) -> str:
    resp = await api.post("/api/demo/scenarios/HP/run", params={"as_of": AS_OF})
    assert resp.status_code == 202, resp.text
    return resp.json()["run_id"]


async def _db_ids(pg, run_id: str) -> list[int]:
    async with pg.connection() as conn:
        cur = await conn.execute("SELECT id FROM run_events WHERE run_id = %s ORDER BY id",
                                 (run_id,))
        return [r[0] for r in await cur.fetchall()]


async def test_late_subscriber_gets_full_history_once(api, pg):
    run_id = await _hp_run(api)
    await runner.wait_idle(run_id)

    resp = await api.get(f"/api/runs/{run_id}/events")
    assert resp.status_code == 200
    assert resp.headers["content-type"].startswith("text/event-stream")
    assert resp.headers["cache-control"] == "no-cache"
    assert resp.headers["x-accel-buffering"] == "no"
    frames = parse_sse(resp.text)

    ids = [f["data"]["id"] for f in frames]
    assert ids == await _db_ids(pg, run_id)  # every event, once, in order
    assert ids == sorted(set(ids))
    assert [f["id"] for f in frames] == [str(i) for i in ids]
    assert all(f["event"] == f["data"]["type"] for f in frames)
    assert frames[0]["event"] == "run_started" and frames[-1]["event"] == "run_finished"
    assert frames[-1]["data"]["payload"] == {"status": "APPROVED"}
    assert set(frames[0]["data"]) == {"id", "run_id", "type", "stage", "payload", "created_at"}
    assert frames[0]["data"]["run_id"] == run_id


async def test_reconnect_with_last_event_id_resumes(api, pg):
    run_id = await _hp_run(api)
    await runner.wait_idle(run_id)

    first = parse_sse((await api.get(f"/api/runs/{run_id}/events")).text)[:5]  # connection 1
    last_seen = first[-1]["id"]
    resumed = parse_sse((await api.get(f"/api/runs/{run_id}/events",
                                       headers={"Last-Event-ID": last_seen})).text)
    all_ids = await _db_ids(pg, run_id)
    assert resumed[0]["data"]["id"] == all_ids[5]
    assert [f["data"]["id"] for f in first + resumed] == all_ids  # no gaps, no duplicates

    via_query = parse_sse((await api.get(f"/api/runs/{run_id}/events",
                                         params={"after": last_seen})).text)
    assert [f["data"]["id"] for f in via_query] == all_ids[5:]
    # the header wins over ?after=; garbage values mean "from the start"
    both = parse_sse((await api.get(f"/api/runs/{run_id}/events", params={"after": "1"},
                                    headers={"Last-Event-ID": last_seen})).text)
    assert [f["data"]["id"] for f in both] == all_ids[5:]
    junk = parse_sse((await api.get(f"/api/runs/{run_id}/events",
                                    headers={"Last-Event-ID": "abc"})).text)
    assert [f["data"]["id"] for f in junk] == all_ids


async def test_reconnect_after_run_finished_closes_immediately(api, pg):
    run_id = await _hp_run(api)
    await runner.wait_idle(run_id)
    last = (await _db_ids(pg, run_id))[-1]
    resp = await asyncio.wait_for(
        api.get(f"/api/runs/{run_id}/events", headers={"Last-Event-ID": str(last)}), 5)
    assert resp.status_code == 200 and parse_sse(resp.text) == []


async def test_unknown_run_is_404(api, pg):
    missing = "00000000-0000-0000-0000-000000000000"
    assert (await api.get(f"/api/runs/{missing}/events")).status_code == 404


class GatedProvider:
    """Fake provider whose extractions wait for `gate`, so a client can subscribe mid-run."""

    def __init__(self, gate: asyncio.Event):
        self.gate, self.inner = gate, FakeProvider(load_truth_index())

    async def extract(self, doc):
        await self.gate.wait()
        return await self.inner.extract(doc)

    async def write_message(self, prompt):
        return await self.inner.write_message(prompt)


async def test_live_subscriber_during_run_sees_history_then_live_without_duplicates(
        api, pg, monkeypatch):
    gate = asyncio.Event()
    monkeypatch.setattr(nodes, "get_provider", lambda on_wait=None: GatedProvider(gate))
    run_id = await _hp_run(api)
    while not await _db_ids(pg, run_id):  # run_started persisted; intake is parked on the gate
        await asyncio.sleep(0.01)

    stream = asyncio.create_task(api.get(f"/api/runs/{run_id}/events"))
    while not bus._subs.get(run_id):  # the client is subscribed
        await asyncio.sleep(0.01)
    assert not stream.done()
    gate.set()
    resp = await asyncio.wait_for(stream, 60)
    await runner.wait_idle(run_id)

    ids = [f["data"]["id"] for f in parse_sse(resp.text)]
    assert ids == await _db_ids(pg, run_id)
    assert resp.text.rstrip().endswith("}") and "event: run_finished" in resp.text
    assert bus._subs.get(run_id) is None  # unsubscribed once the stream closed
