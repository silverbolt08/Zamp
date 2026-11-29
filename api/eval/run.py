"""Run the 25 ground-truth vendors through the real workflow and score the first decisions.

    python -m eval.run [--llm cache|live] [--only ID,ID]

Run from api/. Uses the database and Neo4j from the environment (.env). Each run goes to its
first decision (no portal replies, no staff decisions) as of the synthetic build date, in
dataset `eval` (the demo runs and the demo graph are untouched). Email is always console.

--llm cache (default): recorded Gemini readings where they exist (the demo scenarios); every
other document is read by the test reader from the synthetic truth index. The output says how
many documents came from each. --llm live: Gemini reads every document (about 100 calls; the
free tier allows 20 a day per model).
"""
from __future__ import annotations

import argparse
import asyncio
import json
import os
import sys
import time
from datetime import UTC, datetime
from pathlib import Path
from uuid import UUID, uuid4

SYNTH = Path(__file__).resolve().parents[1] / "synth_out"
AS_OF = "2026-11-27"  # synthetic build date


def _configure(llm: str) -> None:
    os.environ["EMAIL_PROVIDER"] = "console"
    os.environ["DEMO_CACHE_REPLAY_DELAY_MS"] = "0"
    if llm == "cache":
        os.environ["LLM_PROVIDER"] = "fake"
        os.environ["DEMO_CACHE"] = "on"
    else:
        os.environ["LLM_PROVIDER"] = "gemini"
        os.environ["DEMO_CACHE"] = "off"
    from vte.config import get_settings
    get_settings.cache_clear()


async def _run_one(pool, vid: str):
    from vte.routes.runs import create_and_start
    from vte.routes.uploads import validate_upload
    from vte.workflow import runner

    folder = SYNTH / "eval" / vid
    sub = json.loads((folder / "submission.json").read_text("utf-8"))
    names = sub.pop("documents")
    uploads = [validate_upload(n, (folder / n).read_bytes()) for n in names]
    t0 = time.monotonic()
    run_id = await create_and_start(pool, sub, uploads, scenario_id=vid, as_of=AS_OF,
                                    dataset="eval")
    await runner.wait_idle(run_id)
    return run_id, round(time.monotonic() - t0, 2)


async def _outcome(pool, run_id: UUID) -> tuple[str, list[str], int, int]:
    from vte.db import repo
    async with pool.connection() as conn:
        detail = await repo.get_run_detail(conn, run_id)
        cur = await conn.execute(
            "SELECT payload FROM run_events WHERE run_id = %s AND type = 'document_read'",
            (run_id,))
        reads = [r[0] for r in await cur.fetchall()]
    codes = sorted({c.issue_code.value for c in detail.checks.values() if c.issue_code})
    replayed = sum(bool(p.get("replayed")) for p in reads)
    return detail.status, codes, replayed, len(reads) - replayed


async def main(llm: str, only: list[str] | None) -> int:
    _configure(llm)
    from psycopg.types.json import Jsonb

    from eval.metrics import EvalRow, compute
    from vte.graphdb.client import available_driver, graph_dataset
    from vte.graphdb.writer import seed
    from vte.main import create_app

    truth = json.loads((SYNTH / "ground_truth.json").read_text("utf-8"))
    ids = [v for v in truth if not only or v in only]
    app = create_app(recover=False)
    async with app.router.lifespan_context(app):
        pool, driver = app.state.pool, available_driver()
        if pool is None or driver is None:
            print("Postgres and Neo4j must both be reachable.", file=sys.stderr)
            return 2
        async with pool.connection() as conn:
            await conn.execute("DELETE FROM runs WHERE dataset = 'eval'")
        await seed(driver, graph_dataset("eval"))
        rows, recorded, test_reader = [], 0, 0
        started = datetime.now(UTC)
        print(f"{'id':5} {'expected':15} {'got':15} {'s':>6}  codes")
        for vid in ids:
            run_id, secs = await _run_one(pool, vid)
            got, codes, rep, fake = await _outcome(pool, run_id)
            recorded, test_reader = recorded + rep, test_reader + fake
            exp = truth[vid]
            row = EvalRow(id=vid, expected=exp["expected"], got=got,
                          expected_codes=exp["codes"], got_codes=codes, seconds=secs)
            rows.append(row)
            mark = "" if row.expected == row.got else "   <-- MISMATCH"
            print(f"{vid:5} {row.expected:15} {got:15} {secs:6.1f}  {','.join(codes)}{mark}")
        m = compute(rows)
        print(f"\naccuracy {m.accuracy:.0%}  false rejections {m.false_rejection_rate}  "
              f"false approvals {m.false_approval_rate}  avg {m.avg_seconds}s per vendor")
        source = (f"{recorded} documents from recorded Gemini readings, {test_reader} from the "
                  "test reader (synthetic truth)" if llm == "cache"
                  else f"{test_reader + recorded} documents read live by Gemini")
        print(source)
        async with pool.connection() as conn:
            await conn.execute(
                "INSERT INTO eval_runs (id, started_at, finished_at, llm_mode, metrics, per_vendor) "
                "VALUES (%s, %s, now(), %s, %s, %s)",
                (uuid4(), started, llm,
                 Jsonb({**m.model_dump(), "documents": {"recorded": recorded,
                                                        "test_reader": test_reader}}),
                 Jsonb({r.id: r.model_dump() for r in rows})))
    return 0 if all(r.expected == r.got for r in rows) else 1


def cli() -> None:
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    ap.add_argument("--llm", choices=("cache", "live"), default="cache")
    ap.add_argument("--only", help="comma-separated vendor ids, e.g. V09,V10")
    a = ap.parse_args()
    only = [x.strip() for x in a.only.split(",")] if a.only else None
    if sys.platform == "win32":  # psycopg async needs a selector loop on Windows
        import selectors
        sys.exit(asyncio.run(main(a.llm, only),
                             loop_factory=lambda: asyncio.SelectorEventLoop(
                                 selectors.SelectSelector())))
    sys.exit(asyncio.run(main(a.llm, only)))


if __name__ == "__main__":
    cli()
