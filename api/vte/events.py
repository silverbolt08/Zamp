"""Run event log: persisted in run_events, fanned out live to in-process subscribers."""

import asyncio
from collections.abc import Callable
from typing import Any

from psycopg.rows import dict_row
from psycopg.types.json import Jsonb
from psycopg_pool import AsyncConnectionPool

from vte.db.pool import get_pool

EventRow = dict[str, Any]


class EventBus:
    def __init__(self, pool_getter: Callable[[], AsyncConnectionPool] = get_pool):
        self._pool_getter = pool_getter
        self._subs: dict[str, set[asyncio.Queue]] = {}

    def subscribe(self, run_id) -> asyncio.Queue:
        q: asyncio.Queue = asyncio.Queue()
        self._subs.setdefault(str(run_id), set()).add(q)
        return q

    def unsubscribe(self, run_id, q: asyncio.Queue) -> None:
        subs = self._subs.get(str(run_id))
        if subs:
            subs.discard(q)
            if not subs:
                del self._subs[str(run_id)]

    async def emit(
        self, run_id, type: str, stage: str | None = None, payload: dict | None = None
    ) -> int:
        stage_val = getattr(stage, "value", stage)
        async with self._pool_getter().connection() as conn:
            cur = await conn.cursor(row_factory=dict_row).execute(
                "INSERT INTO run_events (run_id, type, stage, payload) VALUES (%s, %s, %s, %s) "
                "RETURNING id, run_id, type, stage, payload, created_at",
                (run_id, type, stage_val, Jsonb(payload or {})),
            )
            row = await cur.fetchone()
        for q in list(self._subs.get(str(run_id), ())):
            q.put_nowait(row)
        return row["id"]

    async def replay(self, run_id, after_id: int) -> list[EventRow]:
        async with self._pool_getter().connection() as conn:
            cur = await conn.cursor(row_factory=dict_row).execute(
                "SELECT id, run_id, type, stage, payload, created_at FROM run_events "
                "WHERE run_id = %s AND id > %s ORDER BY id",
                (run_id, after_id),
            )
            return await cur.fetchall()


bus = EventBus()
