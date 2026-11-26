
from vte.routes import health


def _patch(monkeypatch, pg: str, neo: str) -> None:
    async def _pg() -> str:
        return pg

    async def _neo() -> str:
        return neo

    monkeypatch.setattr(health, "check_postgres", _pg)
    monkeypatch.setattr(health, "check_neo4j", _neo)


def test_health_reports_component_status(client, monkeypatch):
    _patch(monkeypatch, "ok", "down")
    resp = client.get("/api/health")
    assert resp.status_code == 200
    assert resp.json() == {"status": "degraded", "postgres": "ok", "neo4j": "down"}


def test_health_all_ok(client, monkeypatch):
    _patch(monkeypatch, "ok", "ok")
    resp = client.get("/api/health")
    assert resp.status_code == 200
    assert resp.json() == {"status": "ok", "postgres": "ok", "neo4j": "ok"}
