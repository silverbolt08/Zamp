"""Reset the `demo` dataset: delete its runs (ON DELETE CASCADE removes documents,
extractions, check results, events, messages, portal tokens and vendor replies) and rebuild the
Neo4j demo graph from the seed vendors. `eval` runs are never touched.
"""
from psycopg_pool import AsyncConnectionPool

from vte.graphdb.client import ensure_constraints, make_driver
from vte.graphdb.writer import seed

# Every table holding rows keyed by runs.id; all declare ON DELETE CASCADE (vte/db/schema.sql).
CHILD_TABLES = ("documents", "extractions", "check_results", "run_events", "messages",
                "portal_tokens", "vendor_replies")
_DEMO_RUNS = "SELECT id FROM runs WHERE dataset = 'demo'"


async def reset_demo(pool: AsyncConnectionPool) -> dict[str, int]:
    """Delete demo runs in one transaction; returns rows deleted per table."""
    counts: dict[str, int] = {}
    async with pool.connection() as conn, conn.transaction():
        for table in CHILD_TABLES:
            cur = await conn.execute(
                f"SELECT count(*) FROM {table} WHERE run_id IN ({_DEMO_RUNS})")
            counts[table] = (await cur.fetchone())[0]
        cur = await conn.execute("DELETE FROM runs WHERE dataset = 'demo'")
        counts["runs"] = cur.rowcount
    return counts


async def reseed_graph() -> int:
    """Rebuild the Neo4j demo dataset from the seed vendors; returns how many were seeded."""
    driver = make_driver()
    try:
        await ensure_constraints(driver)
        return await seed(driver, "demo")
    finally:
        await driver.close()
