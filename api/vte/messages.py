"""What the vendor is told, and the guard that keeps reference values out of it.

`vendor_text` on a vendor_action check is the ONLY check content that may reach the vendor.
The LLM, when used, only rewrites a draft built from those items; the result is thrown away
for the fixed template if it times out, fails, leaks a reference value or drops a request.
Nothing here decides anything: the decision is made by vte.decision.
"""
import asyncio
import logging
import re
from collections.abc import Iterable, Mapping
from typing import Literal

from vte.config import get_settings
from vte.llm.base import LLMProvider
from vte.llm.prompts import MESSAGE_PROMPT
from vte.llm.schemas import WrittenMessage
from vte.models import CheckResult, Outcome, Stage

log = logging.getLogger(__name__)

Source = Literal["llm", "template"]
Checks = Iterable[CheckResult] | Mapping[str, CheckResult]

# Reference values shorter than this (after normalising) are ignored by the leak guard: a 1-3
# character string such as "IN" or "A1" would match innocent words everywhere.
MIN_REF_CHARS = 4

_SUBJECTS = {
    "PENDING_VENDOR": "Action needed on your vendor onboarding",
    "PENDING_STAFF": "Your vendor application is under review",
    "APPROVED": "Your vendor application is approved",
    "REJECTED": "Update on your vendor application",
}
_NUMBERED = re.compile(r"^\s*\d+[.)]\s", re.MULTILINE)
_NON_ALNUM = re.compile(r"[^A-Z0-9]")


def _as_list(checks: Checks) -> list[CheckResult]:
    return list(checks.values()) if isinstance(checks, Mapping) else list(checks)


def _norm(text: str) -> str:
    return _NON_ALNUM.sub("", text.upper())


# --- leak guard -------------------------------------------------------------

def reference_values(checks: Checks) -> set[str]:
    """Everything the vendor must never see: each non-empty `evidence.reference_value`, plus
    (for graph checks) the shared identifier and the other vendors' names. The vendor's own
    submitted values (`extracted_value` of other checks) are not references."""
    refs: set[str] = set()
    for c in _as_list(checks):
        for ev in c.evidence:
            if ev.reference_value and ev.reference_value.strip():
                refs.add(ev.reference_value.strip())
            if c.stage is Stage.graph and ev.extracted_value and ev.extracted_value.strip():
                refs.add(ev.extracted_value.strip())
    return refs


def leaks(text: str, refs: set[str]) -> list[str]:
    """The refs that show in `text`, however reformatted.

    Text and ref are reduced to upper-case [A-Z0-9], so spaces, dashes and case do not hide a
    value ("27-AAPFU-0939-F1ZV", "27 aapfu 0939 f1zv"). A ref under MIN_REF_CHARS normalised
    characters is ignored. A ref ending in four digits also leaks when only those digits show
    behind a mask ("****4417", "XXXX 4417").
    """
    found: list[str] = []
    flat = _norm(text)
    for ref in sorted(refs):
        n = _norm(ref)
        if len(n) < MIN_REF_CHARS:
            continue
        hit = n in flat
        tail = re.search(r"\d{4}$", n)
        if not hit and tail:
            hit = re.search(rf"[*xX•]+[\s\-]*{tail.group()}", text) is not None
        if hit:
            found.append(ref)
    return found


def _without_own_name(text: str, company_name: str | None) -> str:
    """The vendor's own name is theirs to read even if a registry holds the same string."""
    if company_name and company_name.strip():
        return re.sub(re.escape(company_name.strip()), " ", text, flags=re.IGNORECASE)
    return text


# --- messages ---------------------------------------------------------------

def _items(checks: Checks) -> list[str]:
    """The vendor_text of each vendor_action check, in check-id order, duplicates removed."""
    texts: list[str] = []
    for c in sorted(_as_list(checks), key=lambda c: c.check_id):
        if c.outcome is Outcome.vendor_action and c.vendor_text and c.vendor_text.strip():
            t = c.vendor_text.strip()
            if t not in texts:
                texts.append(t)
    return texts


def template_message(decision: str, checks: Checks, portal_url: str | None,
                     company_name: str | None = None) -> WrittenMessage:
    """The fixed wording. A rejection carries no reasons; only PENDING_VENDOR lists anything."""
    subject = _SUBJECTS[decision]
    hello = f"Hello {company_name.strip()}," if company_name and company_name.strip() else "Hello,"
    if decision == "PENDING_VENDOR":
        lines = [hello, "", "To continue your onboarding we need the following:", ""]
        lines += [f"{i}. {t}" for i, t in enumerate(_items(checks), 1)]
        if portal_url:
            lines += ["", f"Please use this secure link to respond: {portal_url}"]
        lines += ["", "Your application will continue automatically once we receive these."]
    elif decision == "PENDING_STAFF":
        lines = [hello, "", "Your application is being reviewed by our team. "
                 "We will be in touch if we need anything further."]
    elif decision == "APPROVED":
        lines = [hello, "", "Good news: your vendor application has been approved. "
                 "Thank you for completing onboarding."]
    else:  # REJECTED
        lines = [hello, "", "We're unable to proceed with your application at this time."]
    return WrittenMessage(subject=subject, body="\n".join(lines))


def _prompt(decision: str, company_name: str | None, draft: str) -> str:
    return MESSAGE_PROMPT.format(decision=decision.lower(),
                                 company=(company_name or "the vendor").strip(), draft=draft)


def _usable(msg: WrittenMessage, decision: str, template: WrittenMessage, items: int,
            portal_url: str | None, refs: set[str], company_name: str | None) -> str | None:
    """None if the rewrite may be sent, else why not."""
    if not msg.subject.strip() or not msg.body.strip():
        return "empty subject or body"
    if decision == "PENDING_VENDOR":
        if not portal_url or portal_url not in msg.body:
            return "portal URL missing"
        # Simple completeness check: as many numbered requests as the template has.
        if len(_NUMBERED.findall(msg.body)) < items:
            return "numbered requests dropped"
    shown = _without_own_name(msg.subject + "\n" + msg.body, company_name)
    if leaks(shown, refs):
        return "leaked a reference value"  # never log the value itself
    return None


async def compose_vendor_message(
    provider: LLMProvider, decision: str, checks: Checks, portal_url: str | None,
    company_name: str | None = None, *, timeout_s: float | None = None,
) -> tuple[WrittenMessage, Source]:
    """The vendor message and where it came from. Never raises and never takes longer than
    `message_llm_timeout_s` (default 20 s): any trouble means the template.

    Only PENDING_VENDOR and APPROVED are rewritten; PENDING_STAFF and REJECTED have nothing
    to personalise (and a rejection must carry no reasons), so they are template-only and make
    no model call. The model is given the decision kind, the company's own name, and a draft
    holding the vendor_text items and portal link. Never checks, evidence, codes or refs.
    """
    template = template_message(decision, checks, portal_url, company_name)
    if decision not in ("PENDING_VENDOR", "APPROVED"):
        return template, "template"
    budget = timeout_s if timeout_s is not None else get_settings().message_llm_timeout_s
    try:
        async with asyncio.timeout(budget):
            msg = await provider.write_message(_prompt(decision, company_name, template.body))
    except TimeoutError:
        log.warning("vendor message: model took over %ss; using template", budget)
        return template, "template"
    except Exception as e:  # LLMUnavailable or anything unexpected: the run must go on
        log.warning("vendor message: model failed (%s); using template", type(e).__name__)
        return template, "template"
    why = _usable(msg, decision, template, len(_items(checks)), portal_url,
                  reference_values(checks), company_name)
    if why:
        log.warning("vendor message: rewrite rejected (%s); using template", why)
        return template, "template"
    return msg, "llm"


# --- staff ------------------------------------------------------------------

def staff_summary(decision: str, checks: Checks) -> str:
    """Staff-only plain-words summary: each non-ok check's own summary, with its reference
    values. Deterministic; may contain reference values, so it is never sent to the vendor."""
    lines = [f"Decision: {decision}"]
    problems = [c for c in sorted(_as_list(checks), key=lambda c: c.check_id)
                if c.outcome is not Outcome.ok]
    if not problems:
        lines.append("No issues found: every check passed.")
    for c in problems:
        refs = sorted({e.reference_value.strip() for e in c.evidence
                       if e.reference_value and e.reference_value.strip()})
        extra = f" (reference: {'; '.join(refs)})" if refs else ""
        lines.append(f"- {c.summary}{extra} [{c.check_id}]")
    return "\n".join(lines)
