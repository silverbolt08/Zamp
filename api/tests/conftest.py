import asyncio
import os
import sys

# Must be set before vte.config.get_settings() is first called: app-level tests and the
# LangGraph checkpointer must never touch the dev database.
from vte.config import get_settings

# Derive the test URL from the configured one (same host/port/credentials, database vte_test).
os.environ["DATABASE_URL"] = os.environ.get(
    "TEST_DATABASE_URL", get_settings().database_url.rsplit("/", 1)[0] + "/vte_test"
)
get_settings.cache_clear()
os.environ["LLM_PROVIDER"] = "fake"
os.environ["EMAIL_PROVIDER"] = "console"

if sys.platform == "win32":
    # psycopg's async mode cannot run on the default Proactor loop.
    asyncio.set_event_loop_policy(asyncio.WindowsSelectorEventLoopPolicy())

import pytest
from fastapi.testclient import TestClient

from vte.db.pool import apply_schema, make_pool
from vte.graphdb.client import ensure_constraints, make_driver
from vte.main import create_app

TABLES = (
    "runs, documents, extractions, check_results, run_events, messages, "
    "portal_tokens, vendor_replies, eval_runs"
)


@pytest.fixture
def client() -> TestClient:
    return TestClient(create_app())


@pytest.fixture
async def pg():
    pool = make_pool()
    await pool.open()
    try:
        await apply_schema(pool)
        async with pool.connection() as conn:
            await conn.execute(f"TRUNCATE {TABLES} CASCADE")
        yield pool
    finally:
        await pool.close()


@pytest.fixture
async def neo():
    driver = make_driver()
    try:
        await ensure_constraints(driver)
        yield driver
        await driver.execute_query("MATCH (n {dataset: 'test'}) DETACH DELETE n")
    finally:
        await driver.close()


def pytest_collection_modifyitems(items):
    for item in items:
        if {"pg", "neo"} & set(getattr(item, "fixturenames", ())):
            item.add_marker(pytest.mark.integration)
