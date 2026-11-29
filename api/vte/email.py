"""Sending the vendor's email. `send` never raises: the workflow must go on if mail fails."""
import asyncio
import logging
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


async def send(to: str, subject: str, body: str) -> SendResult:
    """Resend when EMAIL_PROVIDER=resend and a key is set, else log it and return `console`.
    EMAIL_TO_OVERRIDE, when set, replaces the recipient. Only the original recipient's domain is logged,
    never the address or the API key."""
    s = get_settings()
    recipient = (s.email_to_override or "").strip() or to
    domain = _domain(to)  # the original recipient's; never the address itself
    if s.email_provider != "resend" or not s.resend_api_key:
        log.info("email (console) to domain %s: %s\n%s", domain, subject, body)
        return SendResult("console")
    key = s.resend_api_key
    params = {"from": s.email_from, "to": [recipient], "subject": subject, "text": body}

    def _send():
        resend.api_key = key
        return resend.Emails.send(params)

    try:
        res = await asyncio.wait_for(asyncio.to_thread(_send), SEND_TIMEOUT_S)
    except TimeoutError:
        log.error("email to domain %s timed out after %ss", domain, SEND_TIMEOUT_S)
        return SendResult("failed")
    except Exception as e:  # message may echo the key: log the type only
        log.error("email to domain %s failed (%s)", domain, type(e).__name__)
        return SendResult("failed")
    pid = res.get("id") if isinstance(res, dict) else None
    log.info("email sent to domain %s", domain)
    return SendResult("sent", pid if isinstance(pid, str) else None)
