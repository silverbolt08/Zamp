"""Sending the vendor's email. `send` never raises: the workflow must go on if mail fails."""
import asyncio
import logging
import re
from dataclasses import dataclass
from typing import Literal

import resend

from vte.config import get_settings

log = logging.getLogger(__name__)

SEND_TIMEOUT_S = 15


@dataclass(frozen=True)
class SendResult:
    delivery: Literal["sent", "console", "failed"]
    provider_id: str | None = None


def _domain(address: str) -> str:
    return address.rsplit("@", 1)[-1] if "@" in address else "?"


_PORTAL_TOKEN = re.compile(r"(/portal/)[^\s/?#]+")


async def send(to: str | None, subject: str, body: str,
               idempotency_key: str | None = None) -> SendResult:
    """Resend when EMAIL_PROVIDER=resend and a key is set, else log it and return `console`.
    EMAIL_TO_OVERRIDE, when set, replaces the recipient; with no recipient at all the result is
    `failed`. Only the original recipient's domain is logged, never the address or the API key,
    and the console log masks portal tokens. `idempotency_key` (e.g. "<run_id>:<attempt>") is
    passed to Resend so a retried send is not delivered twice. A `failed` after the 15 s
    timeout may still have been delivered: the worker thread cannot be cancelled."""
    s = get_settings()
    recipient = (s.email_to_override or "").strip() or (to or "").strip()
    domain = _domain(to or "")  # the original recipient's; never the address itself
    if not recipient:
        log.error("email not sent: no recipient")
        return SendResult("failed")
    if s.email_provider != "resend" or not s.resend_api_key:
        log.info("email (console) to domain %s: %s\n%s", domain, subject,
                 _PORTAL_TOKEN.sub(r"\g<1>****", body))
        return SendResult("console")
    key = s.resend_api_key
    params = {"from": s.email_from, "to": [recipient], "subject": subject, "text": body}
    options = {"idempotency_key": idempotency_key} if idempotency_key else None

    def _send():
        resend.api_key = key
        return resend.Emails.send(params, options) if options else resend.Emails.send(params)

    try:
        res = await asyncio.wait_for(asyncio.to_thread(_send), SEND_TIMEOUT_S)
    except TimeoutError:
        log.error("email to domain %s timed out after %ss", domain, SEND_TIMEOUT_S)
        return SendResult("failed")
    except Exception as e:  # noqa: BLE001 -- message may echo the key: log the type only
        log.error("email to domain %s failed (%s)", domain, type(e).__name__)
        return SendResult("failed")
    pid = res.get("id") if isinstance(res, dict) else None
    log.info("email sent to domain %s", domain)
    return SendResult("sent", pid if isinstance(pid, str) else None)
