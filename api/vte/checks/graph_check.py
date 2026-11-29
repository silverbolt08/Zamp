"""Graph stage checks: does this vendor share a bank account, PAN, GSTIN, phone, address,
signatory or e-mail domain with another vendor, especially a rejected one? Each link becomes
one check whose summary is the path staff see."""
import asyncio
import hashlib
import logging

from neo4j import AsyncDriver
from neo4j.exceptions import DriverError, Neo4jError

from vte.checks.catalog import make_result
from vte.graphdb.queries import Link, Standing, path_summary, shared_links, vendor_standing
from vte.graphdb.writer import upsert_vendor
from vte.identity import vendor_key
from vte.models import CheckResult, Evidence, IssueCode, Stage

log = logging.getLogger(__name__)

GRAPH_TIMEOUT_S = 15
UNAVAILABLE_ID = "graph.unavailable"
PREVIOUSLY_REJECTED_ID = "graph.previously_rejected"
DEPENDS_ON = ["graph"]

# Submission fields that feed the vendor key or an identifier node: a change to any of them
# means the graph check must run again.
GRAPH_FIELDS = frozenset({
    "legal_name", "company_name", "gstin", "vat_number", "pan", "bank_account", "ifsc", "iban",
    "address", "pincode", "phone", "email", "signatory_name"})

_SLUG = {"BankAccount": "bank_account", "PAN": "pan", "GSTIN": "gstin", "Phone": "phone",
         "Address": "address", "EmailDomain": "email_domain", "Signatory": "signatory"}
_FIELD = {"BankAccount": "bank_account", "PAN": "pan", "GSTIN": "gstin", "Phone": "phone",
          "Address": "address", "EmailDomain": "email", "Signatory": "signatory_name"}
_REJECTED_CODE = {"BankAccount": IssueCode.SHARED_BANK_WITH_REJECTED,
                  "PAN": IssueCode.SHARED_PAN_WITH_REJECTED}
_RULE = {
    "BankAccount": "A bank account used by a rejected vendor means reject; used by any other "
                   "vendor, staff review.",
    "PAN": "A PAN held by a rejected vendor means reject; held by any other vendor, staff "
           "review.",
    "GSTIN": "A GSTIN registered to another vendor needs staff review.",
    "Signatory": "The same signatory at another vendor may be a related party: staff review.",
    "Phone": "The same phone number at another vendor may be a related party: staff review.",
    "Address": "A shared address only adds to the risk score (registered-agent offices count "
               "less).",
    "EmailDomain": "A shared company e-mail domain only adds to the risk score.",
}
_NO_LINKS_RULE = ("Check the vendor's bank account, PAN, GSTIN, phone, address, signatory and "
                  "e-mail domain against every other vendor in the graph.")


def graph_changed(changed: list[str] | None) -> list[str] | None:
    """`changed` plus "graph" when any identifier field changed (None stays None)."""
    if changed is None:
        return None
    if "graph" not in changed and any(c.removeprefix("field:") in GRAPH_FIELDS
                                      for c in changed if c.startswith("field:")):
        return [*changed, "graph"]
    return list(changed)


def _hash8(key: str) -> str:
    return hashlib.sha256(key.encode()).hexdigest()[:8]


def _link_check(this_name: str, link: Link) -> CheckResult:
    label = link.identifier_label
    if label in _REJECTED_CODE and link.other_status == "REJECTED":
        code, severity = _REJECTED_CODE[label], None
    elif label in ("BankAccount", "PAN", "GSTIN", "Signatory", "Phone"):
        # Severity is the link's weight, so a shared bank account outweighs a shared phone.
        code, severity = IssueCode.GRAPH_LINK_REVIEW, link.weight
    else:  # Address, EmailDomain: counted in risk only
        code, severity = None, link.weight
    evidence = [Evidence(field=_FIELD[label], extracted_value=link.identifier_display,
                         reference_value=link.other_name)]
    return make_result(f"graph.{_SLUG[label]}.{_hash8(link.other_key)}", Stage.graph, code,
                       path_summary(this_name, link), _RULE[label], evidence, DEPENDS_ON,
                       severity=severity)


def graph_checks(this_name: str, links: list[Link]) -> list[CheckResult]:
    """One check per link; a single ok `graph.no_links` when there are none."""
    if not links:
        return [make_result("graph.no_links", Stage.graph, None,
                            "No shared identifiers with other vendors", _NO_LINKS_RULE, [],
                            DEPENDS_ON)]
    return [_link_check(this_name, x) for x in links]


_PREVIOUSLY_REJECTED_RULE = ("A vendor rejected before is never approved automatically when "
                             "it applies again: staff review.")


def previously_rejected(standing: Standing | None, run_id: str | None) -> bool:
    """The vendor's own node is REJECTED, and not by this run (R28). A seeded rejection has
    no run; so has a node rejected before the rejecting run was recorded."""
    return (standing is not None and standing.status == "REJECTED"
            and (standing.rejected_run_id is None or standing.rejected_run_id != run_id))


def previously_rejected_check(standing: Standing) -> CheckResult:
    """Staff only: names the earlier status and date; no vendor wording."""
    when = (standing.rejected_at or "")[:10] or "an earlier date"
    return make_result(
        PREVIOUSLY_REJECTED_ID, Stage.graph, IssueCode.GRAPH_LINK_REVIEW,
        f"Previously rejected vendor is resubmitting (REJECTED on {when})",
        _PREVIOUSLY_REJECTED_RULE,
        [Evidence(field="vendor_status", reference_value=f"REJECTED on {when}")],
        DEPENDS_ON, severity=1.0)


def unavailable_check() -> CheckResult:
    return make_result(UNAVAILABLE_ID, Stage.graph, IssueCode.GRAPH_LINK_REVIEW,
                       "Relationship graph unavailable — staff to verify links", _NO_LINKS_RULE,
                       [], DEPENDS_ON)


def _name(submission: dict) -> str:
    for field in ("legal_name", "company_name"):
        v = submission.get(field)
        if isinstance(v, str) and v.strip():
            return v.strip()
    return "This vendor"


async def graph_stage_checks(driver: AsyncDriver | None, dataset: str, submission: dict,
                             run_id: str | None,
                             former_keys: list[str] | None = None) -> list[CheckResult]:
    """Upsert the vendor (UNDER_REVIEW), read its shared links, turn them into checks. A
    vendor whose own node was already REJECTED before this run also gets a staff-review
    check (R28). A missing or failing graph is a staff-review check, never a silent pass."""
    if driver is None:
        return [unavailable_check()]
    if vendor_key(submission) is None:
        return [make_result("graph.no_identity", Stage.graph, None,
                            "Not enough identity to check links", _NO_LINKS_RULE, [],
                            DEPENDS_ON)]
    try:
        async with asyncio.timeout(GRAPH_TIMEOUT_S):
            key = await upsert_vendor(driver, dataset, submission, run_id, "UNDER_REVIEW")
            links = await shared_links(driver, dataset, key)
            standing = await vendor_standing(driver, dataset, key)
            # A REJECTED node this vendor left under an earlier key (a reply changed its
            # GSTIN / legal name, R36 "kept") still counts as a previous rejection.
            for old in former_keys or []:
                if old != key and not previously_rejected(standing, run_id):
                    earlier = await vendor_standing(driver, dataset, old)
                    if previously_rejected(earlier, run_id):
                        standing = earlier
    except (Neo4jError, DriverError, OSError, TimeoutError):
        log.exception("vendor graph check failed for run %s; flagging for staff", run_id)
        return [unavailable_check()]
    own = [previously_rejected_check(standing)] if previously_rejected(standing, run_id) else []
    return own + graph_checks(_name(submission), links)
