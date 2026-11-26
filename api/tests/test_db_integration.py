import pytest

from vte.db.pool import apply_schema
from vte.graphdb.client import ensure_constraints

EXPECTED_TABLES = {
    "runs", "documents", "extractions", "check_results", "run_events",
    "messages", "portal_tokens", "vendor_replies", "eval_runs",
}  # fmt: skip

pytestmark = pytest.mark.integration


async def test_schema_applies_twice(pg):
    await apply_schema(pg)
    await apply_schema(pg)
    async with pg.connection() as conn:
        cur = await conn.execute(
            "SELECT table_name FROM information_schema.tables WHERE table_schema = 'public'"
        )
        found = {row[0] for row in await cur.fetchall()}
    assert EXPECTED_TABLES <= found


async def test_constraints_idempotent_and_enforced(neo):
    await ensure_constraints(neo)
    await ensure_constraints(neo)
    await neo.execute_query("CREATE (:PAN {dataset: 'test', value: 'ABCDE1234F'})")
    with pytest.raises(Exception, match="already exists"):
        await neo.execute_query("CREATE (:PAN {dataset: 'test', value: 'ABCDE1234F'})")
    # same value in another dataset is fine
    await neo.execute_query("CREATE (:PAN {dataset: 'test', value: 'ZZZZZ9999Z'})")


async def test_probes_report_ok(pg, neo, monkeypatch):
    from vte.routes import health

    monkeypatch.setattr("vte.routes.health.get_pool", lambda: pg)
    monkeypatch.setattr("vte.routes.health.get_driver", lambda: neo)
    assert await health.check_postgres() == "ok"
    assert await health.check_neo4j() == "ok"
