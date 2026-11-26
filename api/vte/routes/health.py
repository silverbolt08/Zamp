import asyncio
import logging

from fastapi import APIRouter

from vte.db.pool import get_pool
from vte.graphdb.client import get_driver

log = logging.getLogger(__name__)
router = APIRouter()

PROBE_TIMEOUT_S = 3.0


async def check_postgres() -> str:
    """Return "ok" or "down"; never raises."""
    try:
        async with asyncio.timeout(PROBE_TIMEOUT_S):
            async with get_pool().connection() as conn:
                await conn.execute("SELECT 1")
        return "ok"
    except Exception as exc:  # noqa: BLE001 - probes must never raise
        log.warning("postgres health probe failed: %r", exc)
        return "down"


async def check_neo4j() -> str:
    """Return "ok" or "down"; never raises."""
    try:
        async with asyncio.timeout(PROBE_TIMEOUT_S):
            await get_driver().execute_query("RETURN 1")
        return "ok"
    except Exception as exc:  # noqa: BLE001 - probes must never raise
        log.warning("neo4j health probe failed: %r", exc)
        return "down"


@router.get("/health")
async def health() -> dict[str, str]:
    postgres = await check_postgres()
    neo4j = await check_neo4j()
    status = "ok" if postgres == "ok" and neo4j == "ok" else "degraded"
    return {"status": status, "postgres": postgres, "neo4j": neo4j}
