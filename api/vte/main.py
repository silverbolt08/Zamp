import asyncio
import logging
import os
import sys
from contextlib import asynccontextmanager
from pathlib import Path

from fastapi import FastAPI, HTTPException
from fastapi.responses import FileResponse
from langgraph.checkpoint.postgres.aio import AsyncPostgresSaver

from vte.config import get_settings
from vte.db.pool import apply_schema, close_pool, get_pool, make_checkpointer_pool
from vte.graphdb.client import (
    close_driver,
    ensure_constraints,
    get_driver,
    graph_dataset,
    set_available,
)
from vte.graphdb.writer import seed_if_empty
from vte.portal import TokenLogFilter
from vte.routes import dashboard, demo, eval, health, portal, runs
from vte.workflow import runner
from vte.workflow.build import build_graph

log = logging.getLogger(__name__)

if sys.platform == "win32":
    # psycopg's async mode cannot run on the default Proactor loop (local dev on Windows).
    asyncio.set_event_loop_policy(asyncio.WindowsSelectorEventLoopPolicy())


# Portal links carry a bearer token in the path: never write it to the access log.
for _name in ("uvicorn.access", "uvicorn.error"):
    logging.getLogger(_name).addFilter(TokenLogFilter())

STARTUP_TIMEOUT_S = 5
# A fresh cloud database (or its private network) can take a while to accept connections when
# the container starts. Keep trying for this long, with back-off, before giving up.
STARTUP_RETRY_S = float(os.environ.get("STARTUP_RETRY_S", "90"))
SEED_TIMEOUT_S = 30


async def _safely(label: str, coro) -> None:
    try:
        await coro
    except Exception:
        log.exception("error during shutdown: %s", label)


@asynccontextmanager
async def lifespan(app: FastAPI):
    # Postgres is retried with back-off for STARTUP_RETRY_S (a cloud database may still be waking).
    # On failure the backend's app.state attribute stays None and its (closed) module-level
    # pool/driver stays in place, so health keeps reporting "down" truthfully.
    app.state.pool = None
    app.state.checkpointer_pool = None
    app.state.checkpointer = None
    app.state.driver = None
    if not get_settings().database_url.strip():
        log.error("DATABASE_URL is empty: set it to the database's connection URL "
                  "(on Railway, a reference to the Postgres service's DATABASE_URL)")
    loop = asyncio.get_running_loop()
    deadline = loop.time() + STARTUP_RETRY_S
    delay = 1.0
    while True:
        pool = get_pool()
        cp_pool = None
        try:
            await pool.open(wait=True, timeout=STARTUP_TIMEOUT_S)
            await apply_schema(pool)
            cp_pool = make_checkpointer_pool()
            await cp_pool.open(wait=True, timeout=STARTUP_TIMEOUT_S)
            saver = AsyncPostgresSaver(cp_pool)
            await saver.setup()
            app.state.pool, app.state.checkpointer_pool, app.state.checkpointer = pool, cp_pool, saver
            runner.configure(build_graph(saver))
            if getattr(app.state, "recover", True):
                await runner.recover_interrupted()
            break
        except Exception:
            await _safely("close pool", close_pool())
            if cp_pool is not None:
                await _safely("close checkpointer pool", cp_pool.close())
            if loop.time() + delay >= deadline:
                log.exception("Postgres unavailable at startup; continuing (health will report down)")
                break
            log.warning("Postgres not reachable yet; retrying in %.0f s", delay, exc_info=True)
            await asyncio.sleep(delay)
            delay = min(delay * 2, 10.0)
    driver = get_driver()
    try:
        async with asyncio.timeout(STARTUP_TIMEOUT_S):
            await ensure_constraints(driver)
        app.state.driver = driver
        set_available(driver)
    except Exception:
        log.exception("Neo4j unavailable at startup; continuing (health will report down)")
        await _safely("close driver", driver.close())
    if app.state.driver is not None:
        # A seed failure must not disable the graph: keep the driver, log, carry on.
        try:
            async with asyncio.timeout(SEED_TIMEOUT_S):
                await seed_if_empty(driver, graph_dataset("demo"))
        except Exception:
            log.exception("Seeding the demo vendor graph failed; continuing without seed data")
    try:
        yield
    finally:
        await _safely("stop runs", runner.shutdown())
        if app.state.checkpointer_pool is not None:
            await _safely("close checkpointer pool", app.state.checkpointer_pool.close())
        await _safely("close pool", close_pool())
        await _safely("close driver", close_driver())


def _serve_web(app: FastAPI) -> None:
    """Production: serve the built web app on the same port as the API. A path that names a
    file in the build is that file; any other non-API path is the single-page app."""
    dist = get_settings().web_dist
    if not dist or not Path(dist, "index.html").is_file():
        return
    root = Path(dist).resolve()
    index = root / "index.html"

    @app.get("/{path:path}", include_in_schema=False)
    async def web(path: str) -> FileResponse:
        if path == "api" or path.startswith("api/"):
            raise HTTPException(404, "Not found.")
        target = (root / path).resolve()
        if path and target.is_file() and target.is_relative_to(root):
            return FileResponse(target)
        return FileResponse(index, headers={"Cache-Control": "no-cache"})


def create_app(recover: bool = True) -> FastAPI:
    """`recover=False` for a second process sharing the database (the evaluation CLI): only the
    api server may mark runs it finds RUNNING as interrupted."""
    app = FastAPI(title="Vendor Trust Engine", lifespan=lifespan)
    app.state.recover = recover
    app.include_router(health.router, prefix="/api")
    app.include_router(runs.router, prefix="/api")
    app.include_router(demo.router, prefix="/api")
    app.include_router(portal.router, prefix="/api")
    app.include_router(dashboard.router, prefix="/api")
    app.include_router(eval.router, prefix="/api")
    _serve_web(app)
    return app


app = create_app()

