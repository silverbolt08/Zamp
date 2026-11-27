"""Delete every run of the `demo` dataset (and, via ON DELETE CASCADE, all its documents,
extractions, check results, events, messages, portal tokens and vendor replies).

    python -m scripts.reset_demo        (from api/)

`eval` runs are never touched.
"""
import asyncio
import sys

from psycopg_pool import AsyncConnectionPool

from vte.db.pool import apply_schema, make_pool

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
    # Task 19: seed Neo4j demo dataset
    return counts


async def _main() -> None:
    pool = make_pool()
    await pool.open()
    try:
        await apply_schema(pool)
        counts = await reset_demo(pool)
    finally:
        await pool.close()
    detail = ", ".join(f"{t}={n}" for t, n in counts.items() if t != "runs")
    print(f"deleted {counts['runs']} demo runs (cascaded: {detail})")


if __name__ == "__main__":
    if sys.platform == "win32":
        # psycopg's async mode cannot run on the default Proactor loop.
        asyncio.set_event_loop_policy(asyncio.WindowsSelectorEventLoopPolicy())
    asyncio.run(_main())
