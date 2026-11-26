import logging
from importlib import resources

from psycopg.rows import dict_row
from psycopg_pool import AsyncConnectionPool

from vte.config import get_settings

log = logging.getLogger(__name__)

_pool: AsyncConnectionPool | None = None


def make_pool(url: str | None = None) -> AsyncConnectionPool:
    """Build an unopened pool; the caller awaits `pool.open()`."""
    return AsyncConnectionPool(url or get_settings().database_url, open=False)


def make_checkpointer_pool(url: str | None = None) -> AsyncConnectionPool:
    """Pool for AsyncPostgresSaver, which requires autocommit and dict rows."""
    return AsyncConnectionPool(
        url or get_settings().database_url,
        open=False,
        kwargs={"autocommit": True, "prepare_threshold": 0, "row_factory": dict_row},
    )


def get_pool() -> AsyncConnectionPool:
    """Process-wide pool (unopened until the app lifespan opens it)."""
    global _pool
    if _pool is None:
        _pool = make_pool()
    return _pool


async def close_pool() -> None:
    global _pool
    if _pool is not None:
        await _pool.close()
        _pool = None


async def apply_schema(pool: AsyncConnectionPool) -> None:
    """Idempotently create all application tables."""
    sql = resources.files("vte.db").joinpath("schema.sql").read_text(encoding="utf-8")
    async with pool.connection() as conn:
        await conn.execute(sql)
