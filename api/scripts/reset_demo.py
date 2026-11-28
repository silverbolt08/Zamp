"""CLI: reset the demo dataset (runs + vendor graph).

    python -m scripts.reset_demo        (from api/)
"""
import asyncio
import sys

from vte.db.pool import apply_schema, make_pool
from vte.demo_reset import reseed_graph, reset_demo


async def _main() -> None:
    pool = make_pool()
    await pool.open()
    try:
        await apply_schema(pool)
        counts = await reset_demo(pool)
    finally:
        await pool.close()
    seeded = await reseed_graph()
    detail = ", ".join(f"{t}={n}" for t, n in counts.items() if t != "runs")
    print(f"deleted {counts['runs']} demo runs (cascaded: {detail}); seeded {seeded} graph vendors")


if __name__ == "__main__":
    if sys.platform == "win32":
        # psycopg's async mode cannot run on the default Proactor loop.
        asyncio.set_event_loop_policy(asyncio.WindowsSelectorEventLoopPolicy())
    asyncio.run(_main())
