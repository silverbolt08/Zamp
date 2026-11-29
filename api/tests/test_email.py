"""Email sending: console fallback, Resend (patched, never live), recipient override."""
import logging
import time

import pytest

from vte import email as email_mod
from vte.config import get_settings


@pytest.fixture
def settings(monkeypatch):
    def _set(**env):
        for k in ("EMAIL_PROVIDER", "RESEND_API_KEY", "EMAIL_TO_OVERRIDE", "EMAIL_FROM"):
            monkeypatch.delenv(k, raising=False)
        for k, v in env.items():
            monkeypatch.setenv(k, v)
        get_settings.cache_clear()
    yield _set
    monkeypatch.undo()
    get_settings.cache_clear()


class Recorder:
    def __init__(self, result=None, exc=None, sleep=0.0):
        self.payloads, self.result, self.exc, self.sleep = [], result, exc, sleep

    def __call__(self, params):
        self.payloads.append(params)
        time.sleep(self.sleep)
        if self.exc:
            raise self.exc
        return self.result or {"id": "re_123"}


async def test_email_falls_back_to_console_without_key(settings, monkeypatch):
    settings(EMAIL_PROVIDER="resend")  # provider asked for, but no key
    rec = Recorder()
    monkeypatch.setattr(email_mod.resend.Emails, "send", rec)
    r = await email_mod.send("v@example.com", "Subj", "Body")
    assert r.delivery == "console" and r.provider_id is None and rec.payloads == []


async def test_email_console_provider_never_calls_resend(settings, monkeypatch):
    settings(EMAIL_PROVIDER="console", RESEND_API_KEY="re_key")
    rec = Recorder()
    monkeypatch.setattr(email_mod.resend.Emails, "send", rec)
    assert (await email_mod.send("v@example.com", "S", "B")).delivery == "console"
    assert rec.payloads == []


async def test_resend_success(settings, monkeypatch):
    settings(EMAIL_PROVIDER="resend", RESEND_API_KEY="re_key", EMAIL_FROM="from@x.dev")
    rec = Recorder()
    monkeypatch.setattr(email_mod.resend.Emails, "send", rec)
    r = await email_mod.send("v@example.com", "Subj", "Body")
    assert (r.delivery, r.provider_id) == ("sent", "re_123")
    assert rec.payloads == [{"from": "from@x.dev", "to": ["v@example.com"],
                             "subject": "Subj", "text": "Body"}]


async def test_email_override_replaces_recipient(settings, monkeypatch, caplog):
    settings(EMAIL_PROVIDER="resend", RESEND_API_KEY="re_key", EMAIL_TO_OVERRIDE="me@test.dev")
    rec = Recorder()
    monkeypatch.setattr(email_mod.resend.Emails, "send", rec)
    with caplog.at_level(logging.INFO, logger="vte.email"):
        await email_mod.send("vendor@secretcorp.com", "S", "B")
    assert rec.payloads[0]["to"] == ["me@test.dev"]
    assert "vendor@secretcorp.com" not in caplog.text and "secretcorp.com" in caplog.text
    assert "re_key" not in caplog.text


async def test_resend_error_returns_failed(settings, monkeypatch):
    settings(EMAIL_PROVIDER="resend", RESEND_API_KEY="re_key")
    monkeypatch.setattr(email_mod.resend.Emails, "send", Recorder(exc=RuntimeError("401 re_key")))
    r = await email_mod.send("v@example.com", "S", "B")
    assert r.delivery == "failed" and r.provider_id is None


async def test_resend_timeout_returns_failed(settings, monkeypatch):
    settings(EMAIL_PROVIDER="resend", RESEND_API_KEY="re_key")
    monkeypatch.setattr(email_mod, "SEND_TIMEOUT_S", 0.05)
    monkeypatch.setattr(email_mod.resend.Emails, "send", Recorder(sleep=0.5))
    assert (await email_mod.send("v@example.com", "S", "B")).delivery == "failed"


async def test_resend_response_without_id_is_still_sent(settings, monkeypatch):
    settings(EMAIL_PROVIDER="resend", RESEND_API_KEY="re_key")
    monkeypatch.setattr(email_mod.resend.Emails, "send", Recorder(result={"weird": 1}))
    r = await email_mod.send("v@example.com", "S", "B")
    assert r.delivery == "sent" and r.provider_id is None


async def test_no_recipient_returns_failed_without_raising(settings, monkeypatch):
    settings(EMAIL_PROVIDER="resend", RESEND_API_KEY="re_key")
    rec = Recorder()
    monkeypatch.setattr(email_mod.resend.Emails, "send", rec)
    for to in (None, "", "  "):
        assert (await email_mod.send(to, "S", "B")).delivery == "failed"
    assert rec.payloads == []


async def test_idempotency_key_is_passed_to_resend(settings, monkeypatch):
    settings(EMAIL_PROVIDER="resend", RESEND_API_KEY="re_key")
    seen = {}

    def fake_send(params, options=None):
        seen["options"] = options
        return {"id": "re_9"}

    monkeypatch.setattr(email_mod.resend.Emails, "send", fake_send)
    r = await email_mod.send("v@example.com", "S", "B", idempotency_key="run1:1")
    assert r.delivery == "sent" and seen["options"] == {"idempotency_key": "run1:1"}


async def test_console_log_masks_portal_token(settings, caplog):
    settings(EMAIL_PROVIDER="console")
    with caplog.at_level(logging.INFO, logger="vte.email"):
        await email_mod.send("v@example.com", "S", "Use http://x/portal/SECRETtok-123 now")
    assert "SECRETtok" not in caplog.text and "/portal/****" in caplog.text
