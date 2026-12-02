import pytest
from fastapi.testclient import TestClient

from vte import main
from vte.config import get_settings
from vte.db import pool as pool_mod
from vte.graphdb import client as client_mod
from vte.routes import health


@pytest.fixture
def fresh_backends(monkeypatch):
    """Reset cached settings and module-level pool/driver around each test."""

    def reset():
        get_settings.cache_clear()
        pool_mod._pool = None
        client_mod._driver = None

    reset()
    yield monkeypatch
    reset()


def test_app_starts_and_reports_down_when_backends_unreachable(fresh_backends):
    fresh_backends.setenv("DATABASE_URL", "postgresql://u:p@127.0.0.1:1/x")
    fresh_backends.setenv("NEO4J_URI", "bolt://127.0.0.1:1")
    fresh_backends.setattr(main, "STARTUP_TIMEOUT_S", 0.5)
    fresh_backends.setattr(main, "STARTUP_RETRY_S", 0)
    with TestClient(main.create_app()) as client:
        resp = client.get("/api/health")
        assert resp.status_code == 200
        assert resp.json() == {"status": "degraded", "postgres": "down", "neo4j": "down"}
        state = client.app.state
        assert state.pool is None and state.checkpointer is None and state.driver is None


async def test_probes_never_raise_on_dead_backends(fresh_backends):
    fresh_backends.setenv("DATABASE_URL", "postgresql://u:p@127.0.0.1:1/x")
    fresh_backends.setenv("NEO4J_URI", "bolt://127.0.0.1:1")
    fresh_backends.setattr(health, "PROBE_TIMEOUT_S", 0.5)
    assert await health.check_postgres() == "down"
    assert await health.check_neo4j() == "down"


@pytest.mark.integration
def test_lifespan_sets_up_live_stack(fresh_backends):
    with TestClient(main.create_app()) as client:
        assert client.get("/api/health").json() == {
            "status": "ok",
            "postgres": "ok",
            "neo4j": "ok",
        }
        state = client.app.state
        assert state.pool is not None
        assert state.checkpointer is not None
        assert state.driver is not None


def test_startup_retries_postgres_until_it_answers(fresh_backends):
    """A database that refuses the first attempts (a cloud database still waking) is retried."""
    calls = {"n": 0}
    real_open = pool_mod.AsyncConnectionPool.open

    async def flaky_open(self, *a, **kw):
        calls["n"] += 1
        if calls["n"] == 1:
            raise OSError("database not ready")
        return await real_open(self, *a, **kw)

    fresh_backends.setattr(pool_mod.AsyncConnectionPool, "open", flaky_open)
    fresh_backends.setattr(main, "STARTUP_RETRY_S", 30)
    with TestClient(main.create_app()) as client:
        assert client.app.state.pool is not None
        assert client.get("/api/health").json()["postgres"] == "ok"
    assert calls["n"] >= 2
