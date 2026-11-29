"""Vendor portal: tokens, the vendor-safe issue list, reply validation, closed links, races."""
import asyncio
import hashlib
import io
import json
import logging
from datetime import UTC, datetime, timedelta
from uuid import UUID

import httpx
import pytest
from PIL import Image
from portal_helpers import (
    detail,
    e3_reply_file,
    events,
    messages,
    reply,
    start,
    token_of,
)

from vte import portal
from vte.checks.catalog import make_result
from vte.db import repo
from vte.main import create_app
from vte.messages import _norm, reference_values
from vte.models import Evidence, IssueCode, Stage
from vte.workflow import nodes, runner

GSTIN_REF = "27AAPFU0939F1ZV"


@pytest.fixture
async def api(pg, neo):  # neo: empties demo__test; the lifespan reseeds it
    app = create_app()
    async with app.router.lifespan_context(app):
        transport = httpx.ASGITransport(app=app)
        async with httpx.AsyncClient(transport=transport, base_url="http://test") as client:
            yield client


async def _pending_run(pg, checks=(), submission=None) -> str:
    sub = submission or {"company_name": "Acme", "legal_name": "Acme Pvt Ltd",
                         "country": "IN", "email": "a@acme.example"}
    async with pg.connection() as conn, conn.transaction():
        run_id = await repo.create_run(conn, "demo", None, sub)
        for c in checks:
            await repo.save_check(conn, run_id, c)
        await repo.set_status(conn, run_id, "PENDING_VENDOR", pending=True)
    return str(run_id)


async def _count(pg, sql: str, *args) -> int:
    async with pg.connection() as conn:
        return (await (await conn.execute(sql, args)).fetchone())[0]


# -- tokens ---------------------------------------------------------------------------------


async def test_token_is_random_hashed_and_expires_in_14_days(pg):
    run_id = await _pending_run(pg)
    async with pg.connection() as conn:
        first = await portal.issue_token(conn, run_id)
        second = await portal.issue_token(conn, run_id)
        cur = await conn.execute(
            "SELECT token_hash, expires_at - created_at, closed_at FROM portal_tokens "
            "WHERE run_id = %s ORDER BY created_at", (run_id,))
        rows = await cur.fetchall()
        assert len(first) >= 43 and first != second  # token_urlsafe(32)
        assert [r[0] for r in rows] == [hashlib.sha256(t.encode()).hexdigest()
                                        for t in (first, second)]
        assert all(first not in str(r) and second not in str(r) for r in rows)
        assert rows[0][1] == timedelta(days=14)
        assert rows[0][2] is not None and rows[1][2] is None  # earlier token closed on issue
        assert str(await portal.resolve(conn, second)) == run_id
        with pytest.raises(portal.TokenClosed):
            await portal.resolve(conn, first)
        with pytest.raises(portal.TokenUnknown):
            await portal.resolve(conn, "not-a-token")
        await repo.set_status(conn, run_id, "APPROVED", decided=True)
        with pytest.raises(portal.TokenClosed):
            await portal.resolve(conn, second)


def test_access_log_masks_portal_tokens():
    rec = logging.LogRecord("uvicorn.access", logging.INFO, __file__, 1,
                            '%s - "%s %s HTTP/%s" %d',
                            ("1.2.3.4", "POST", "/api/portal/abcDEF_123-x/reply", "1.1", 202),
                            None)
    assert portal.TokenLogFilter().filter(rec)
    assert "abcDEF_123-x" not in rec.getMessage()
    assert "/api/portal/****/reply" in rec.getMessage()


# -- the vendor-safe issue list -------------------------------------------------------------


async def test_portal_get_never_contains_reference_values(api, pg):
    # E2B through the workflow
    run_id = await start(api, "E2B")
    token = await token_of(api, run_id)
    resp = await api.get(f"/api/portal/{token}")
    assert resp.status_code == 200
    body = resp.json()
    assert set(body) == {"company_name", "issues", "expires_at"}
    assert body["company_name"] == "Verma Packaging"
    async with pg.connection() as conn:
        history = await repo.all_checks(conn, run_id)
    _assert_no_refs(resp.text, history, own="Verma Packaging Pvt Ltd")

    # an E4-like run: registry reference values and another vendor's name on its checks
    checks = [
        make_result("consistency.match.gstin", Stage.consistency, IssueCode.FIELD_MISMATCH,
                    f"GSTIN differs from the registry value {GSTIN_REF}", "rule",
                    [Evidence(field="gstin", extracted_value="27AAPFU0939F1ZW",
                              reference_value=GSTIN_REF)],
                    ["field:gstin", "doc:GST_CERTIFICATE"],
                    vendor_text="The GSTIN on your GST certificate doesn't match the GSTIN you "
                                "entered. Please check and re-enter it, or upload the correct "
                                "GST certificate."),
        make_result("graph.phone.ab12cd34", Stage.graph, IssueCode.GRAPH_LINK_REVIEW,
                    "Acme -> Phone ****0562 <- Lotus Exports", "rule",
                    [Evidence(field="phone", extracted_value="+91 98111 40562",
                              reference_value="Lotus Exports")], ["graph"]),
        make_result("intake.required.ADDRESS_PROOF", Stage.intake, IssueCode.DOC_MISSING,
                    "ADDRESS_PROOF not provided", "rule", [], ["doc:ADDRESS_PROOF"],
                    vendor_text="Please upload your address proof."),
    ]
    run_id = await _pending_run(pg, checks)
    async with pg.connection() as conn:
        token = await portal.issue_token(conn, run_id)
    resp = await api.get(f"/api/portal/{token}")
    assert resp.status_code == 200
    _assert_no_refs(resp.text, checks)
    issues = resp.json()["issues"]
    assert [(i["index"], i["kind"], i["doc_type"], i["field"]) for i in issues] == [
        (0, "field", None, "gstin"), (1, "document", "GST_CERTIFICATE", None),
        (2, "document", "ADDRESS_PROOF", None)]
    assert all(set(i) == {"index", "kind", "doc_type", "field", "label", "text", "request"}
               for i in issues)
    assert [i["request"] for i in issues] == [1, 1, 2]


def _assert_no_refs(text: str, checks, own: str = "") -> None:
    """No reference value (however formatted), check id, issue code or staff summary. A ref
    inside the vendor's own name is theirs (the leak guard's rule too)."""
    flat = _norm(text)
    for ref in reference_values(checks):
        n = _norm(ref)
        if len(n) < 4 or (own and n in _norm(own)):
            continue
        assert n not in flat, ref
    for c in checks:
        assert c.check_id not in text
        if c.issue_code:
            assert c.issue_code.value not in text
        if c.outcome.value != "ok":
            assert c.summary not in text


# -- replies --------------------------------------------------------------------------------


def _locked_pdf() -> bytes:
    from portal_helpers import E3_REPLY
    from pypdf import PdfReader, PdfWriter
    w = PdfWriter()
    for page in PdfReader(E3_REPLY).pages:
        w.add_page(page)
    w.encrypt("secret")
    buf = io.BytesIO()
    w.write(buf)
    return buf.getvalue()


def _jpeg_photo() -> bytes:
    img = Image.new("RGB", (64, 48), (200, 150, 120))  # a "selfie": no document at all
    buf = io.BytesIO()
    img.save(buf, "JPEG")
    return buf.getvalue()


async def test_bad_file_reply_keeps_run_pending(api, pg):
    """Review Focus 1: a 0-byte PDF and a photo that is not a document are accepted, marked
    unreadable on re-check, and the run waits again with a new link; an oversize file is
    refused up front; the right file afterwards still gets the run approved."""
    run_id = await start(api, "E3")
    token1 = await token_of(api, run_id)

    resp = await reply(api, token1, {"doc_0": ("scan.pdf", b"", "application/pdf")})
    assert resp.status_code == 202, resp.text
    await runner.wait_idle(run_id)
    d = await detail(api, run_id)
    assert d["status"] == "PENDING_VENDOR"
    codes = {c["issue_code"] for c in d["checks"].values() if c["outcome"] != "ok"}
    assert {"DOC_UNREADABLE", "DOC_MISSING"} <= codes
    token2 = await token_of(api, run_id)
    assert token2 != token1
    assert (await api.get(f"/api/portal/{token1}")).status_code == 410
    assert len([m for m in d["messages"] if m["audience"] == "vendor"]) == 2

    issues = (await api.get(f"/api/portal/{token2}")).json()["issues"]
    unreadable = next(i for i in issues if i["kind"] == "document" and i["doc_type"] is None)
    resp = await reply(api, token2, {f"doc_{unreadable['index']}":
                                     ("selfie.jpg", _jpeg_photo(), "image/jpeg")})
    assert resp.status_code == 202, resp.text
    await runner.wait_idle(run_id)
    d = await detail(api, run_id)
    assert d["status"] == "PENDING_VENDOR"
    bad = [c for c in d["checks"].values() if c["issue_code"] == "DOC_UNREADABLE"]
    assert len(bad) == 1  # the photo; the earlier empty file's request was replaced
    token3 = await token_of(api, run_id)

    issues = (await api.get(f"/api/portal/{token3}")).json()["issues"]
    unreadable = next(i for i in issues if i["kind"] == "document" and i["doc_type"] is None)
    resp = await reply(api, token3, {f"doc_{unreadable['index']}":
                                     ("locked.pdf", _locked_pdf(), "application/pdf")})
    assert resp.status_code == 202, resp.text
    await runner.wait_idle(run_id)
    d = await detail(api, run_id)
    assert d["status"] == "PENDING_VENDOR"
    bad = [c for c in d["checks"].values() if c["issue_code"] == "DOC_UNREADABLE"]
    assert len(bad) == 1  # the password-protected PDF
    token3 = await token_of(api, run_id)

    big = b"%PDF-1.4\n" + b"0" * (25 * 1024 * 1024)
    resp = await reply(api, token3, {"doc_0": ("scan25.pdf", big, "application/pdf")})
    assert resp.status_code == 422 and "10 MB" in resp.json()["detail"]
    assert (await detail(api, run_id))["status"] == "PENDING_VENDOR"
    assert await token_of(api, run_id) == token3  # nothing consumed

    issues = (await api.get(f"/api/portal/{token3}")).json()["issues"]
    slot = next(i for i in issues if i["doc_type"] == "ADDRESS_PROOF")
    resp = await reply(api, token3, {f"doc_{slot['index']}": e3_reply_file()["doc_0"]})
    assert resp.status_code == 202
    await runner.wait_idle(run_id)
    assert (await detail(api, run_id))["status"] == "APPROVED"


async def test_reply_validation_errors(api, pg):
    run_id = await start(api, "E3")
    token = await token_of(api, run_id)
    cases = [
        ({}, None, None, "at least"),
        ({"doc_0": ("a.txt", b"hello", "text/plain")}, None, None, "PDF, PNG or JPEG"),
        ({"doc_5": e3_reply_file()["doc_0"]}, None, None, "doc_5"),
        (None, {"gstin": "27AAAAA0000A1Z5"}, None, "gstin"),
        (None, None, "x" * 2001, "2000"),
    ]
    for files, fields, note, needle in cases:
        resp = await reply(api, token, files, fields=fields, note=note)
        assert resp.status_code == 422, (needle, resp.text)
        assert needle in resp.json()["detail"], resp.json()
    resp = await api.post(f"/api/portal/{token}/reply", data={"fields": "[1"})
    assert resp.status_code == 422
    assert await _count(pg, "SELECT count(*) FROM vendor_replies") == 0
    assert (await detail(api, run_id))["status"] == "PENDING_VENDOR"
    assert (await api.get(f"/api/portal/{token}")).status_code == 200


async def test_note_only_reply_goes_to_staff_review_after_vendor_issues(api, pg):
    run_id = await start(api, "E3")
    token = await token_of(api, run_id)
    resp = await reply(api, token, e3_reply_file(), note="Our office moved last month.")
    assert resp.status_code == 202
    await runner.wait_idle(run_id)
    d = await detail(api, run_id)
    assert d["status"] == "PENDING_STAFF"
    note = d["checks"]["intake.vendor_note.2"]
    assert note["issue_code"] == "VENDOR_NOTE" and note["outcome"] == "staff_review"
    assert any(e["extracted_value"] == "Our office moved last month." for e in note["evidence"])
    types = [t for t, _, _ in await events(pg, run_id)]
    assert types.count("paused") == 2 and "run_finished" not in types


# -- closed links and races -----------------------------------------------------------------


async def test_closed_and_expired_tokens_return_410(api, pg):
    assert (await api.get("/api/portal/nope")).status_code == 404
    assert (await api.get("/api/portal/nope")).json() == {"detail": "This link is not valid."}

    run_id = await start(api, "E3")
    token = await token_of(api, run_id)
    assert (await reply(api, token, e3_reply_file())).status_code == 202
    await runner.wait_idle(run_id)
    assert (await detail(api, run_id))["status"] == "APPROVED"
    for resp in (await api.get(f"/api/portal/{token}"),
                 await reply(api, token, e3_reply_file())):
        assert resp.status_code == 410
        assert resp.json() == {"detail": "This request is closed."}

    run_id = await start(api, "E3")
    token = await token_of(api, run_id)
    async with pg.connection() as conn:
        await conn.execute("UPDATE portal_tokens SET expires_at = now() - interval '1 day' "
                           "WHERE run_id = %s", (run_id,))
    assert (await api.get(f"/api/portal/{token}")).status_code == 410
    assert (await reply(api, token, e3_reply_file())).status_code == 410
    assert (await detail(api, run_id))["portal_url"] is None


async def test_concurrent_reply_returns_409(api, pg):
    run_id = await start(api, "E3")
    token = await token_of(api, run_id)
    a, b = await asyncio.gather(reply(api, token, e3_reply_file()),
                                reply(api, token, e3_reply_file()))
    assert sorted([a.status_code, b.status_code]) == [202, 409], (a.text, b.text)
    await runner.wait_idle(run_id)
    assert (await detail(api, run_id))["status"] == "APPROVED"
    assert await _count(pg, "SELECT count(*) FROM vendor_replies WHERE run_id = %s",
                        run_id) == 1
    types = [t for t, _, _ in await events(pg, run_id)]
    assert types.count("resumed") == 1 and types.count("vendor_replied") == 1


async def test_reply_claim_is_atomic(pg):
    """Two transactions claim the same paused run at once: exactly one wins."""
    run_id = await _pending_run(pg)
    async with pg.connection() as conn:
        token = await portal.issue_token(conn, run_id)

    async def claim():
        async with pg.connection() as conn, conn.transaction():
            won = await repo.claim_for_reply(conn, run_id, portal.hash_token(token))
            await asyncio.sleep(0.2)  # hold the transaction open while the other tries
            return won

    results = await asyncio.gather(claim(), claim())
    assert sorted(results) == [False, True]
    async with pg.connection() as conn:
        assert (await repo.get_run(conn, run_id))["status"] == "RUNNING"


async def test_claim_needs_an_open_token(pg):
    run_id = await _pending_run(pg)
    async with pg.connection() as conn:
        old = await portal.issue_token(conn, run_id)
        new = await portal.issue_token(conn, run_id)  # closes the old link
        async with conn.transaction():
            assert not await repo.claim_for_reply(conn, run_id, portal.hash_token(old))
        await conn.execute("UPDATE portal_tokens SET expires_at = now() - interval '1 s' "
                           "WHERE token_hash = %s", (portal.hash_token(new),))
        async with conn.transaction():
            assert not await repo.claim_for_reply(conn, run_id, portal.hash_token(new))
        assert (await repo.get_run(conn, run_id))["status"] == "PENDING_VENDOR"


async def test_old_link_after_the_next_round_opened_is_410(api, pg, monkeypatch):
    """I3: a reply that passed the link check, then finished uploading after another reply's
    re-check opened a new round, must not act: 410, and the new link stays open."""
    run_id = await start(api, "E3")
    old = await token_of(api, run_id)
    resp = await reply(api, old, {"doc_0": ("empty.pdf", b"", "application/pdf")})
    assert resp.status_code == 202
    await runner.wait_idle(run_id)
    new = await token_of(api, run_id)
    assert new != old

    real = portal.open_token
    calls = []

    async def stale_first(conn, token):
        calls.append(token)
        if len(calls) == 1:  # the check ran back when the old link was still open
            return portal.OpenToken(UUID(run_id), datetime.now(UTC))
        return await real(conn, token)

    monkeypatch.setattr(portal, "open_token", stale_first)
    resp = await reply(api, old, e3_reply_file())
    assert resp.status_code == 410, resp.text
    monkeypatch.setattr(portal, "open_token", real)
    assert await token_of(api, run_id) == new
    assert (await detail(api, run_id))["status"] == "PENDING_VENDOR"
    assert await _count(pg, "SELECT count(*) FROM vendor_replies WHERE run_id = %s",
                        run_id) == 1


async def test_reply_while_rechecking_is_409(api, pg, monkeypatch):
    run_id = await start(api, "E3")
    token = await token_of(api, run_id)
    gate = asyncio.Event()

    async def blocked_resume(run_id_, reply_):
        await gate.wait()
        await real_resume(run_id_, reply_)

    real_resume = runner.resume_vendor
    monkeypatch.setattr(runner, "resume_vendor", blocked_resume)
    first = asyncio.create_task(reply(api, token, e3_reply_file()))
    await asyncio.sleep(0.5)
    async with pg.connection() as conn:
        assert (await repo.get_run(conn, run_id))["status"] == "RUNNING"
    second = await reply(api, token, e3_reply_file())
    assert second.status_code == 409, second.text
    gate.set()
    assert (await first).status_code == 202
    await runner.wait_idle(run_id)
    assert (await detail(api, run_id))["status"] == "APPROVED"


# -- what staff see -------------------------------------------------------------------------


async def test_portal_url_only_while_token_open(api, pg):
    from vte.config import get_settings
    run_id = await start(api, "E3")
    d = await detail(api, run_id)
    assert d["portal_url"].startswith(get_settings().public_base_url.rstrip("/") + "/portal/")
    token = d["portal_url"].rsplit("/", 1)[1]
    async with pg.connection() as conn:
        await conn.execute("UPDATE portal_tokens SET closed_at = now() WHERE run_id = %s",
                           (run_id,))
    assert (await detail(api, run_id))["portal_url"] is None
    async with pg.connection() as conn:
        await conn.execute("UPDATE portal_tokens SET closed_at = NULL WHERE run_id = %s",
                           (run_id,))
    assert (await detail(api, run_id))["portal_url"] == d["portal_url"]
    assert (await reply(api, token, e3_reply_file())).status_code == 202
    await runner.wait_idle(run_id)
    d = await detail(api, run_id)
    assert d["status"] == "APPROVED" and d["portal_url"] is None
    assert {m["audience"] for m in d["messages"]} == {"vendor", "staff"}
    hp = await start(api, "HP")  # never pending: never a link
    assert (await detail(api, hp))["portal_url"] is None


async def test_staff_message_never_emailed(api, pg, monkeypatch):
    sent = []
    real = nodes.email.send

    async def spy(to, subject, body, idempotency_key=None):
        sent.append((to, subject, body, idempotency_key))
        return await real(to, subject, body, idempotency_key=idempotency_key)

    monkeypatch.setattr(nodes.email, "send", spy)
    run_id = await start(api, "E3")
    assert len(sent) == 1
    to, _, _, key = sent[0]
    sub = (await detail(api, run_id))["submission"]
    assert to == sub["email"] and key == f"{run_id}:1:vendor"
    staff = [m for m in await messages(pg, run_id) if m["audience"] == "staff"]
    assert len(staff) == 1 and staff[0]["delivery"] == "console"
    assert staff[0]["recipient"] == "staff" and staff[0]["source"] is None
    assert all(staff[0]["body"] != b for _, _, b, _ in sent)
    assert "Decision: PENDING_VENDOR" in staff[0]["body"]
    msgs = json.dumps([m for m in await messages(pg, run_id)], default=str)
    assert "intake.required.ADDRESS_PROOF" in msgs  # staff summary names checks; vendor doesn't
    assert "intake.required" not in sent[0][2]
