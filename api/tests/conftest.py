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
# The workflow writes graph nodes to "<dataset>__test" (never the real demo graph).
os.environ["GRAPH_DATASET_SUFFIX"] = "__test"
get_settings.cache_clear()
os.environ["LLM_PROVIDER"] = "fake"
os.environ["EMAIL_PROVIDER"] = "console"
# The committed demo cache holds Gemini readings of the demo documents; with it on, tests that
# use the fake reader on demo files would replay Gemini instead. Tests that want it opt in.
os.environ["DEMO_CACHE"] = "off"
os.environ["DEMO_CACHE_REPLAY_DELAY_MS"] = "0"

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


_CLEAN_TEST_GRAPH = ("MATCH (n) WHERE n.dataset = 'test' OR n.dataset ENDS WITH '__test' "
                     "DETACH DELETE n")


@pytest.fixture
async def neo():
    """Neo4j driver; test datasets ("test", "*__test") are emptied before and after."""
    driver = make_driver()
    try:
        await ensure_constraints(driver)
        await driver.execute_query(_CLEAN_TEST_GRAPH)
        yield driver
        await driver.execute_query(_CLEAN_TEST_GRAPH)
    finally:
        await driver.close()


def pytest_collection_modifyitems(items):
    for item in items:
        if {"pg", "neo"} & set(getattr(item, "fixturenames", ())):
            item.add_marker(pytest.mark.integration)
