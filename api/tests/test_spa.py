"""Production image: the API also serves the built web app with a single-page-app fallback."""
import httpx

from vte.config import get_settings
from vte.main import create_app


def _client(app):
    return httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://test")


async def test_spa_fallback(tmp_path, monkeypatch):
    (tmp_path / "index.html").write_text("<!doctype html><title>app</title>", "utf-8")
    (tmp_path / "assets").mkdir()
    (tmp_path / "assets" / "app.js").write_text("console.log(1)", "utf-8")
    (tmp_path.parent / "secret.txt").write_text("no", "utf-8")
    monkeypatch.setenv("WEB_DIST", str(tmp_path))
    get_settings.cache_clear()
    try:
        async with _client(create_app()) as c:
            for path in ("/", "/runs/abc", "/portal/xyz", "/dashboard?tab=pending"):
                r = await c.get(path)
                assert r.status_code == 200 and "<title>app</title>" in r.text, path
            js = await c.get("/assets/app.js")
            assert js.text == "console.log(1)"
            assert "no" != (await c.get("/../secret.txt")).text
            assert (await c.get("/api/nope")).status_code == 404
            assert (await c.get("/api/health")).status_code in (200, 503)
    finally:
        get_settings.cache_clear()


async def test_no_web_dist_no_fallback():
    async with _client(create_app()) as c:
        assert (await c.get("/runs/abc")).status_code == 404
