"""Shared helpers for the portal / pause-resume integration tests."""
import json
from pathlib import Path

from vte.workflow import runner

SCENARIOS = Path(__file__).resolve().parent.parent / "synth_out" / "scenarios"
E3_REPLY = SCENARIOS / "E3" / "reply" / "address_proof_electricity.pdf"
AS_OF = "2026-11-27"  # synth build date


async def start(api, scenario: str) -> str:
    resp = await api.post(f"/api/demo/scenarios/{scenario}/run", params={"as_of": AS_OF})
    assert resp.status_code == 202, resp.text
    run_id = resp.json()["run_id"]
    await runner.wait_idle(run_id)
    return run_id


async def detail(api, run_id: str) -> dict:
    resp = await api.get(f"/api/runs/{run_id}")
    assert resp.status_code == 200, resp.text
    return resp.json()


async def token_of(api, run_id: str) -> str:
    url = (await detail(api, run_id))["portal_url"]
    assert url and "/portal/" in url, url
    return url.rsplit("/portal/", 1)[1]


async def reply(api, token: str, files: dict[str, tuple] | None = None,
                fields: dict | None = None, note: str | None = None):
    """POST a portal reply as multipart. `files` maps form name -> (filename, bytes, type)."""
    data = {}
    if fields is not None:
        data["fields"] = json.dumps(fields)
    if note is not None:
        data["note"] = note
    parts = [(name, f) for name, f in (files or {}).items()]
    return await api.post(f"/api/portal/{token}/reply", data=data, files=parts or None)


async def events(pg, run_id: str) -> list[tuple[str, str | None, dict]]:
    async with pg.connection() as conn:
        cur = await conn.execute(
            "SELECT type, stage, payload FROM run_events WHERE run_id = %s ORDER BY id", (run_id,))
        return [tuple(r) for r in await cur.fetchall()]


async def messages(pg, run_id: str) -> list[dict]:
    async with pg.connection() as conn:
        cur = await conn.execute(
            "SELECT audience, subject, body, recipient, delivery, source, portal_url "
            "FROM messages WHERE run_id = %s ORDER BY created_at, id", (run_id,))
        cols = [c.name for c in cur.description]
        return [dict(zip(cols, r)) for r in await cur.fetchall()]


async def check_rows(pg, run_id: str) -> list[tuple[str, int]]:
    async with pg.connection() as conn:
        cur = await conn.execute(
            "SELECT check_id, attempt FROM check_results WHERE run_id = %s ORDER BY id",
            (run_id,))
        return [tuple(r) for r in await cur.fetchall()]


def e3_reply_file() -> dict[str, tuple]:
    return {"doc_0": (E3_REPLY.name, E3_REPLY.read_bytes(), "application/pdf")}
