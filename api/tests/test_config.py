import pytest
from pydantic import ValidationError

from vte.config import Settings


def test_settings_defaults(monkeypatch):
    for name in Settings.model_fields:
        monkeypatch.delenv(name.upper(), raising=False)
    s = Settings(_env_file=None)
    assert s.llm_provider == "fake"
    assert s.demo_cache == "on"
    assert s.portal_token_ttl_days == 14
    assert s.database_url == "postgresql://vte:vte-dev-password@localhost:5432/vte"
    assert s.neo4j_password == "vte-dev-password"
    assert s.gemini_fallback_model == "gemini-3.5-flash-lite"
    assert s.demo_cache_replay_delay_ms == 1500
    assert s.gemini_model_timeout_s == 25


def test_empty_fallback_model_means_none(monkeypatch):
    monkeypatch.setenv("GEMINI_FALLBACK_MODEL", "")
    assert Settings(_env_file=None).gemini_fallback_model is None
    monkeypatch.setenv("GEMINI_FALLBACK_MODEL", "  ")
    assert Settings(_env_file=None).gemini_fallback_model is None


def test_settings_rejects_bad_provider(monkeypatch):
    monkeypatch.setenv("LLM_PROVIDER", "nope")
    with pytest.raises(ValidationError):
        Settings(_env_file=None)
