"""What the vendor is told, and the guard that keeps reference values out of it.

`vendor_text` on a vendor_action check is the ONLY check content that may reach the vendor.
The LLM, when used, only rewrites a draft built from those items; the result is thrown away
for the fixed template if it times out, fails, leaks a reference value or drops a request.
Nothing here decides anything: the decision is made by vte.decision.
"""
import asyncio
import logging
import re
import unicodedata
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
_URL = re.compile(r"https?://|www\.", re.IGNORECASE)
_MASKS = "*xX\u2022\u25cf\u00b7#\u2026"

# The portal link carries a bearer token, so the model only ever sees this placeholder; the
# real URL is put in after the model's text has passed every check (R33).
PORTAL_PLACEHOLDER = "[PORTAL_LINK]"

# Registry status words are not secrets the vendor can't be told ("Active" is everywhere).
_STATUS_WORDS = {"active", "cancelled", "canceled", "suspended", "inactive"}

# Common look-alikes (Cyrillic/Greek -> Latin), applied after NFKC so a mixed-script spelling
# of a value is still caught. Not exhaustive: the model never sees the values anyway.
_LOOKALIKE = str.maketrans({
    "\u0410": "A", "\u0412": "B", "\u0415": "E", "\u041a": "K", "\u041c": "M",
    "\u041d": "H", "\u041e": "O", "\u0420": "P", "\u0421": "C", "\u0422": "T",
    "\u0425": "X", "\u0430": "a", "\u0435": "e", "\u043e": "o", "\u0440": "p",
    "\u0441": "c", "\u0443": "y", "\u0445": "x", "\u0391": "A", "\u0392": "B",
    "\u0395": "E", "\u0396": "Z", "\u0397": "H", "\u0399": "I", "\u039a": "K",
    "\u039c": "M", "\u039d": "N", "\u039f": "O", "\u03a1": "P", "\u03a4": "T",
    "\u03a5": "Y", "\u03a7": "X", "\u03bf": "o",
})


def _as_list(checks: Checks) -> list[CheckResult]:
    return list(checks.values()) if isinstance(checks, Mapping) else list(checks)


def _fold(text: str) -> str:
    return unicodedata.normalize("NFKC", text).translate(_LOOKALIKE)


def _norm(text: str) -> str:
    return _NON_ALNUM.sub("", _fold(text).upper())


# --- leak guard -------------------------------------------------------------

def reference_values(checks: Checks) -> set[str]:
    """Everything the vendor must never see: each non-empty `evidence.reference_value`, plus
    (for graph checks) the shared identifier and the other vendors' names. The vendor's own
    submitted values (`extracted_value` of other checks) are not references."""
    refs: set[str] = set()
    for c in _as_list(checks):
        for ev in c.evidence:
            rv = (ev.reference_value or "").strip()
            if rv and rv.lower() not in _STATUS_WORDS:
                refs.add(rv)
            if c.stage is Stage.graph and ev.extracted_value and ev.extracted_value.strip():
                refs.add(ev.extracted_value.strip())
    return refs


def leaks(text: str, refs: set[str], own_name: str | None = None) -> list[str]:
    """The refs that show in `text`, however reformatted.

    Text and ref are reduced to upper-case [A-Z0-9], so spaces, dashes and case do not hide a
    value ("27-AAPFU-0939-F1ZV", "27 aapfu 0939 f1zv"). A ref under MIN_REF_CHARS normalised
    characters is ignored. A ref ending in four digits also leaks when only those digits show
    behind a mask ("****4417", "XXXX 4417"). Text is NFKC-folded with a Cyrillic/Greek
    look-alike map first. A ref that lies inside the vendor's own name (`own_name`) is theirs
    to read and is skipped; the text is never edited, so a longer other-vendor name that merely
    contains the vendor's name is still caught.
    """
    found: list[str] = []
    flat = _norm(text)
    folded = _fold(text)
    own = _norm(own_name) if own_name else ""
    for ref in sorted(refs):
        n = _norm(ref)
        if len(n) < MIN_REF_CHARS or (own and n in own):
            continue
        hit = n in flat
        tail = re.search(r"\d{4}$", n)
        if not hit and tail:
            hit = re.search(rf"(?:[{_MASKS}]+|\.{{3}})[\s\-]*{tail.group()}", folded) is not None
        if hit:
            found.append(ref)
    return found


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


def _clean_name(name: str | None) -> str:
    """One line, control characters stripped, capped at 200 characters."""
    if not name:
        return ""
    kept = "".join(" " if ch in "\r\n\t" else ch for ch in name
                   if ch in "\r\n\t" or unicodedata.category(ch)[0] != "C")
    return " ".join(kept.split())[:200]


def _draft(decision: str, checks: Checks, company_name: str | None, link: str | None) -> str:
    """The message body with `link` where the portal link goes (None: no link line)."""
    name = _clean_name(company_name)
    hello = f"Hello {name}," if name else "Hello,"
    if decision == "PENDING_VENDOR":
        lines = [hello, "", "To continue your onboarding we need the following:", ""]
        lines += [f"{i}. {t}" for i, t in enumerate(_items(checks), 1)]
        if link:
            lines += ["", f"Please use this secure link to respond: {link}"]
        lines += ["", "Your application will continue automatically once we receive these."]
    elif decision == "PENDING_STAFF":
        lines = [hello, "", ("Your application is being reviewed by our team. "
                             "We will be in touch if we need anything further.")]
    elif decision == "APPROVED":
        lines = [hello, "", ("Good news: your vendor application has been approved. "
                             "Thank you for completing onboarding.")]
    else:  # REJECTED: no reasons, ever
        lines = [hello, "", "We're unable to proceed with your application at this time."]
    return "\n".join(lines)


def template_message(decision: str, checks: Checks, portal_url: str | None,
                     company_name: str | None = None) -> WrittenMessage:
    """The fixed wording. A rejection carries no reasons; only PENDING_VENDOR lists anything.
    Unknown `decision` raises KeyError (callers pass a RunStatus value)."""
    return WrittenMessage(subject=_SUBJECTS[decision],
                          body=_draft(decision, checks, company_name, portal_url))


def _prompt(decision: str, company_name: str | None, draft: str) -> str:
    return MESSAGE_PROMPT.format(decision=decision.lower(),
                                 company=_clean_name(company_name) or "the vendor", draft=draft)


def _usable(msg: WrittenMessage, items: int, refs: set[str],
            company_name: str | None) -> str | None:
    """None if the rewrite may be sent, else why not. The text still holds the placeholder."""
    if not msg.subject.strip() or not msg.body.strip():
        return "empty subject or body"
    if PORTAL_PLACEHOLDER in msg.subject or msg.body.count(PORTAL_PLACEHOLDER) != 1:
        return "portal placeholder not exactly once in the body"
    text = msg.subject + "\n" + msg.body
    if _URL.search(text.replace(PORTAL_PLACEHOLDER, "")):
        return "unexpected link"
    # Completeness check, kept simple: exactly as many numbered requests as the template has.
    if len(_NUMBERED.findall(msg.body)) != items:
        return "numbered requests added or dropped"
    if leaks(text, refs, company_name):
        return "leaked a reference value"  # never log the value itself
    return None


async def compose_vendor_message(
    provider: LLMProvider, decision: str, checks: Checks, portal_url: str | None,
    company_name: str | None = None, *, timeout_s: float | None = None,
    history: Checks | None = None,
) -> tuple[WrittenMessage, Source]:
    """The vendor message and where it came from. Never raises and never takes longer than
    `message_llm_timeout_s` (default 20 s): any trouble means the template.

    Only PENDING_VENDOR is rewritten (R34); APPROVED, REJECTED and PENDING_STAFF have nothing
    to personalise (and a rejection must carry no reasons), so they are template-only with no
    model call, as is PENDING_VENDOR without a portal URL. The model gets the decision kind,
    the company's own name and a draft holding the vendor_text items and the placeholder
    `[PORTAL_LINK]`: never the real URL (a bearer token), checks, evidence, codes or refs.
    The real URL replaces the placeholder only after the checks on the model's text.

    `checks` are the run's CURRENT checks: the numbered requests come from them only, so a
    request resolved in an earlier attempt is never listed again. `history` (default: `checks`)
    is every check result the run ever had, superseded ones included; the leak guard takes its
    reference values from it.
    """
    template = template_message(decision, checks, portal_url, company_name)
    if decision != "PENDING_VENDOR" or not portal_url:
        return template, "template"
    budget = timeout_s if timeout_s is not None else get_settings().message_llm_timeout_s
    draft = _draft(decision, checks, company_name, PORTAL_PLACEHOLDER)
    try:
        async with asyncio.timeout(budget):
            msg = await provider.write_message(_prompt(decision, company_name, draft))
    except TimeoutError:
        log.warning("vendor message: model took over %ss; using template", budget)
        return template, "template"
    except Exception as e:  # noqa: BLE001 -- LLMUnavailable or anything else: the run goes on
        log.warning("vendor message: model failed (%s); using template", type(e).__name__)
        return template, "template"
    refs = reference_values(history if history is not None else checks)
    why = _usable(msg, len(_items(checks)), refs, company_name)
    if why:
        log.warning("vendor message: rewrite rejected (%s); using template", why)
        return template, "template"
    return WrittenMessage(subject=msg.subject,
                          body=msg.body.replace(PORTAL_PLACEHOLDER, portal_url)), "llm"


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
