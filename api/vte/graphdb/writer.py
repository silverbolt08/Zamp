"""Write vendors and their identifiers to the Neo4j vendor graph, and seed known vendors."""
import re
from dataclasses import dataclass
from datetime import UTC, datetime
from functools import lru_cache
from pathlib import Path

from neo4j import AsyncDriver, AsyncManagedTransaction

from vte.checks.formats import norm_id
from vte.checks.names import normalise_company
from vte.identity import vendor_key

DATA_DIR = Path(__file__).resolve().parents[1] / "data"

# Fixed internal allow-list: identifier label -> relationship type from Vendor.
REL_TYPES = {"BankAccount": "PAYS_TO", "PAN": "HAS_PAN", "GSTIN": "HAS_GSTIN",
             "Address": "REGISTERED_AT", "Phone": "REACHABLE_AT", "EmailDomain": "USES_DOMAIN",
             "Signatory": "SIGNED_BY"}


# When a vendor becomes REJECTED, remember when and by which run (None: the seed), so a later
# run can tell a rejection from before it (R28). A separate SET, before the status SET.
_REJECTION_SET = (
    "SET v.rejected_at = CASE WHEN $status = 'REJECTED' THEN $now ELSE v.rejected_at END, "
    "v.rejected_run_id = CASE WHEN $status = 'REJECTED' THEN $run_id "
    "ELSE v.rejected_run_id END")


@dataclass(frozen=True)
class Identifier:
    label: str
    value: str
    display: str
    registered_agent: bool = False


@lru_cache
def _free_mail_domains() -> frozenset[str]:
    lines = (DATA_DIR / "free_mail_domains.txt").read_text(encoding="utf-8").splitlines()
    return frozenset(x.strip().lower() for x in lines if x.strip())


@lru_cache
def _registered_agent_addresses() -> frozenset[str]:
    lines = (DATA_DIR / "registered_agent_addresses.txt").read_text(encoding="utf-8").splitlines()
    return frozenset(x.strip() for x in lines if x.strip())


def _s(submission: dict, field: str) -> str:
    v = submission.get(field)
    return v.strip() if isinstance(v, str) else ""


def identifiers(submission: dict) -> list[Identifier]:
    """The linkable identifiers present in a submission (empty ones are skipped)."""
    out: list[Identifier] = []
    iban, account, ifsc = norm_id(_s(submission, "iban")), norm_id(_s(submission, "bank_account")), \
        norm_id(_s(submission, "ifsc"))
    if iban:
        out.append(Identifier("BankAccount", iban, "****" + iban[-4:]))
    elif account:
        out.append(Identifier("BankAccount", f"{ifsc}:{account}", "****" + account[-4:]))
    for label, field in (("PAN", "pan"), ("GSTIN", "gstin")):
        raw = _s(submission, field)
        if norm_id(raw):
            out.append(Identifier(label, norm_id(raw), raw))
    address, pincode = _s(submission, "address"), norm_id(_s(submission, "pincode"))
    if normalise_company(address):
        value = f"{normalise_company(address)}|{pincode}"
        out.append(Identifier("Address", value, address,
                              registered_agent=value in _registered_agent_addresses()))
    phone = _s(submission, "phone")
    digits = re.sub(r"\D", "", phone)
    if digits:
        out.append(Identifier("Phone", digits[-10:], phone))
    email = _s(submission, "email")
    domain = email.rsplit("@", 1)[1].strip().lower() if "@" in email else ""
    if domain and domain not in _free_mail_domains():
        out.append(Identifier("EmailDomain", domain, domain))
    signatory = _s(submission, "signatory_name")
    if normalise_company(signatory):
        out.append(Identifier("Signatory", normalise_company(signatory), signatory))
    return out


async def _upsert_tx(tx: AsyncManagedTransaction, dataset: str, key: str, name: str,
                     run_id: str | None, status: str, ids: list[Identifier]) -> None:
    now = datetime.now(UTC).isoformat()
    await tx.run(
        "MERGE (v:Vendor {dataset: $dataset, key: $key}) "
        f"{_REJECTION_SET} "
        # Rejection is sticky: a resubmission must not launder a rejected vendor's status.
        "SET v.name = $name, v.run_id = $run_id, v.updated_at = $now, "
        "v.status = CASE WHEN v.status = 'REJECTED' THEN v.status ELSE $status END",
        dataset=dataset, key=key, name=name, status=status, run_id=run_id, now=now)
    for ident in ids:
        rel = REL_TYPES[ident.label]  # allow-listed; never user input
        # display is safe to show (bank accounts are masked); the latest writer's wins.
        extra = ("SET n.masked = $display " if ident.label == "BankAccount" else
                 "SET n.registered_agent = $agent " if ident.label == "Address" else "")
        await tx.run(
            f"MATCH (v:Vendor {{dataset: $dataset, key: $key}}) "
            f"MERGE (n:{ident.label} {{dataset: $dataset, value: $value}}) "
            f"SET n.display = $display "
            f"{extra}"
            f"MERGE (v)-[:{rel}]->(n)",
            dataset=dataset, key=key, value=ident.value, display=ident.display,
            agent=ident.registered_agent)
    # Detach identifiers this vendor no longer has, then drop any left orphaned.
    await tx.run(
        "MATCH (v:Vendor {dataset: $dataset, key: $key})-[r]->(n) "
        "WHERE n.dataset = $dataset AND NOT (labels(n)[0] + '|' + n.value) IN $keep "
        "DELETE r WITH DISTINCT n WHERE NOT (n)--() DELETE n",
        dataset=dataset, key=key, keep=[f"{i.label}|{i.value}" for i in ids])


async def upsert_vendor(driver: AsyncDriver, dataset: str, submission: dict,
                        run_id: str | None, status: str) -> str:
    """Create or update the vendor and its identifier links; returns the vendor key."""
    key = vendor_key(submission)
    if key is None:
        raise ValueError("submission has neither a tax id nor a legal name")
    name = _s(submission, "legal_name") or _s(submission, "company_name")
    ids = identifiers(submission)
    async with driver.session() as session:
        await session.execute_write(_upsert_tx, dataset, key, name, run_id, status, ids)
    return key


async def _rekey_tx(tx: AsyncManagedTransaction, dataset: str, old: str, new: str,
                   run_id: str) -> str:
    res = await tx.run(
        "MATCH (v:Vendor {dataset: $dataset, key: $old}) WHERE v.run_id = $run_id "
        "OPTIONAL MATCH (o:Vendor {dataset: $dataset, key: $new}) "
        "RETURN v.status AS status, o IS NOT NULL AS taken LIMIT 1",
        dataset=dataset, old=old, new=new, run_id=run_id)
    row = await res.single()
    if row is None:
        return "none"
    if row["status"] == "REJECTED":
        return "kept"  # sticky rejection: never renamed, never stripped
    if not row["taken"]:
        await tx.run("MATCH (v:Vendor {dataset: $dataset, key: $old}) WHERE v.run_id = $run_id "
                     "SET v.key = $new", dataset=dataset, old=old, new=new, run_id=run_id)
        return "renamed"
    # Another node already holds the new key: the upsert lands there. Strip this run's
    # old node of its identifiers (dropping orphans) and delete it once nothing links to it.
    await tx.run(
        "MATCH (v:Vendor {dataset: $dataset, key: $old})-[r]->(n) WHERE v.run_id = $run_id "
        "DELETE r WITH DISTINCT n WHERE NOT (n)--() DELETE n",
        dataset=dataset, old=old, run_id=run_id)
    await tx.run(
        "MATCH (v:Vendor {dataset: $dataset, key: $old}) WHERE v.run_id = $run_id "
        "AND NOT (v)--() DELETE v", dataset=dataset, old=old, run_id=run_id)
    return "detached"


async def rekey_vendor(driver: AsyncDriver, dataset: str, old: str, new: str,
                       run_id: str) -> str:
    """Move this run's vendor node from `old` to `new` key after a reply changed the GSTIN,
    VAT number or legal name, so the next upsert updates it instead of forking a second
    node that would link to itself (R36). Only the node this run last wrote (run_id) is
    touched, a REJECTED node is never touched, and a node that already has `new` is never
    merged into: in that case this run's old node is detached from its identifiers and
    deleted if nothing else links to it. Returns "renamed", "detached", "kept" (REJECTED) or
    "none" (no such node)."""
    if old == new:
        return "none"
    async with driver.session() as session:
        return await session.execute_write(_rekey_tx, dataset, old, new, run_id)


async def set_vendor_status(driver: AsyncDriver, dataset: str, key: str, status: str,
                            run_id: str | None = None) -> None:
    """Set the vendor's status. A REJECTED vendor stays REJECTED unless this is a terminal
    decision (APPROVED or REJECTED); a pending status never downgrades a rejection. A
    rejection also records when and by which run (`rejected_at`, `rejected_run_id`)."""
    await driver.execute_query(
        "MATCH (v:Vendor {dataset: $dataset, key: $key}) "
        f"{_REJECTION_SET} "
        "SET v.updated_at = $now, v.status = CASE "
        "WHEN v.status = 'REJECTED' AND NOT $status IN ['APPROVED', 'REJECTED'] THEN v.status "
        "ELSE $status END",
        dataset=dataset, key=key, status=status, run_id=run_id,
        now=datetime.now(UTC).isoformat())


async def seed(driver: AsyncDriver, dataset: str) -> int:
    """Replace the dataset with the known seed vendors in ONE transaction (all or nothing);
    returns how many were loaded."""
    from synth.scenarios import SEED_VENDORS

    prepared = [(vendor_key(sv.submission()), sv.name, sv.status, identifiers(sv.submission()))
                for sv in SEED_VENDORS]

    async def work(tx: AsyncManagedTransaction) -> None:
        await tx.run("MATCH (n {dataset: $dataset}) DETACH DELETE n", dataset=dataset)
        for key, name, status, ids in prepared:
            await _upsert_tx(tx, dataset, key, name, None, status, ids)

    async with driver.session() as session:
        await session.execute_write(work)
    return len(prepared)


async def seed_if_empty(driver: AsyncDriver, dataset: str) -> bool:
    """Seed when the dataset lacks the full seed set (empty, or a partial/stale seed);
    returns whether it seeded."""
    from synth.scenarios import SEED_VENDORS

    recs, _, _ = await driver.execute_query(
        "MATCH (v:Vendor {dataset: $dataset}) WHERE v.run_id IS NULL RETURN count(v)",
        dataset=dataset)
    if recs[0][0] == len(SEED_VENDORS):
        return False
    await seed(driver, dataset)
    return True
