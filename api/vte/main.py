import logging
import sys
from contextlib import asynccontextmanager

from fastapi import FastAPI
from langgraph.checkpoint.postgres.aio import AsyncPostgresSaver

from vte.db.pool import apply_schema, close_pool, get_pool, make_checkpointer_pool
from vte.graphdb.client import close_driver, ensure_constraints, get_driver
from vte.routes import health

log = logging.getLogger(__name__)

if sys.platform == "win32":
    # psycopg's async mode cannot run on the default Proactor loop (local dev on Windows).
    import asyncio

    asyncio.set_event_loop_policy(asyncio.WindowsSelectorEventLoopPolicy())


@asynccontextmanager
async def lifespan(app: FastAPI):
    app.state.pool = None
    app.state.checkpointer_pool = None
    app.state.checkpointer = None
    app.state.driver = None
    try:
        pool = get_pool()
        await pool.open(wait=True, timeout=5)
        app.state.pool = pool
        await apply_schema(pool)
        cp_pool = make_checkpointer_pool()
        await cp_pool.open(wait=True, timeout=5)
        app.state.checkpointer_pool = cp_pool
        saver = AsyncPostgresSaver(cp_pool)
        await saver.setup()
        app.state.checkpointer = saver
    except Exception:
        log.exception("Postgres unavailable at startup; continuing (health will report down)")
    try:
        driver = get_driver()
        app.state.driver = driver
        await ensure_constraints(driver)
    except Exception:
        log.exception("Neo4j unavailable at startup; continuing (health will report down)")
    try:
        yield
    finally:
        if app.state.checkpointer_pool is not None:
            await app.state.checkpointer_pool.close()
        await close_pool()
        await close_driver()


def create_app() -> FastAPI:
    app = FastAPI(title="Vendor Trust Engine", lifespan=lifespan)
    app.include_router(health.router, prefix="/api")
    return app


app = create_app()
