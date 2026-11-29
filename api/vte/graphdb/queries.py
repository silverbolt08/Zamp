"""Read the vendor graph: identifiers this vendor shares with other vendors, and its 1-hop
subgraph for the staff UI. Bank accounts are only ever shown masked."""
import hashlib
from dataclasses import dataclass

from neo4j import AsyncDriver

from vte.graphdb.weights import REGISTERED_AGENT_ADDRESS_WEIGHT, WEIGHTS

# Identifier label -> how staff read it in a path.
LABEL_TEXT = {"BankAccount": "Bank account", "PAN": "PAN", "GSTIN": "GSTIN", "Phone": "Phone",
              "Address": "Address", "EmailDomain": "Email domain", "Signatory": "Signatory"}


@dataclass(frozen=True)
class Link:
    identifier_label: str
    identifier_display: str
    other_key: str
    other_name: str
    other_status: str
    weight: float


def path_summary(this_name: str, link: Link) -> str:
    """`<this> → <Label> <display> ← <other name> (<other status>)`."""
    return (f"{this_name} → {LABEL_TEXT[link.identifier_label]} {link.identifier_display} ← "
            f"{link.other_name} ({link.other_status})")


def _display(label: str, value: str, display: str | None, masked: str | None) -> str:
    if label == "BankAccount":  # never the raw account number
        return masked or "****" + value[-4:]
    return display or value


def _weight(label: str, registered_agent: bool | None) -> float:
    if label == "Address" and registered_agent:
        return REGISTERED_AGENT_ADDRESS_WEIGHT
    return WEIGHTS[label]


def _link(row) -> Link:
    label = row["label"]
    return Link(identifier_label=label,
                identifier_display=_display(label, row["value"], row["display"], row["masked"]),
                other_key=row["okey"], other_name=row["oname"] or row["okey"],
                other_status=row["ostatus"] or "UNKNOWN",
                weight=_weight(label, row["agent"]))


def _sorted(links: list[Link]) -> list[Link]:
    return sorted(links, key=lambda x: (-x.weight, x.identifier_label, x.other_name, x.other_key))


_IDENT = ("labels(i)[0] AS label, i.value AS value, i.display AS display, i.masked AS masked, "
          "i.registered_agent AS agent")


async def shared_links(driver: AsyncDriver, dataset: str, key: str) -> list[Link]:
    """Every (identifier, other vendor) pair this vendor shares, strongest first. Self-links
    (the same vendor resubmitting) are excluded by key."""
    recs, _, _ = await driver.execute_query(
        "MATCH (v:Vendor {dataset: $ds, key: $key})-[]->(i)<-[]-(o:Vendor {dataset: $ds}) "
        "WHERE o.key <> $key AND i.dataset = $ds "
        f"RETURN {_IDENT}, o.key AS okey, o.name AS oname, o.status AS ostatus",
        ds=dataset, key=key)
    return _sorted([_link(r) for r in recs if r["label"] in WEIGHTS])


@dataclass(frozen=True)
class Standing:
    """The vendor's own node: its status, and when / by which run it was last rejected."""
    status: str | None
    rejected_at: str | None
    rejected_run_id: str | None


async def vendor_standing(driver: AsyncDriver, dataset: str, key: str) -> Standing | None:
    recs, _, _ = await driver.execute_query(
        "MATCH (v:Vendor {dataset: $ds, key: $key}) "
        "RETURN v.status AS status, v.rejected_at AS rejected_at, "
        "v.rejected_run_id AS rejected_run_id LIMIT 1",
        ds=dataset, key=key)
    if not recs:
        return None
    r = recs[0]
    return Standing(r["status"], r["rejected_at"], r["rejected_run_id"])


def _ident_id(label: str, value: str) -> str:
    # Hashed so node ids never carry a raw identifier (bank account numbers in particular).
    return f"i:{label}:{hashlib.sha256(value.encode()).hexdigest()[:16]}"


async def subgraph(driver: AsyncDriver, dataset: str, key: str) -> dict:
    """This vendor, its identifiers and the vendors sharing any of them (1 hop), plus the path
    strings. Empty when the vendor is not in the graph."""
    recs, _, _ = await driver.execute_query(
        "MATCH (v:Vendor {dataset: $ds, key: $key}) "
        "OPTIONAL MATCH (v)-[r]->(i) WHERE i.dataset = $ds "
        "OPTIONAL MATCH (i)<-[r2]-(o:Vendor {dataset: $ds}) WHERE o.key <> $key "
        f"RETURN v.name AS vname, v.status AS vstatus, {_IDENT}, type(r) AS rel, "
        "o.key AS okey, o.name AS oname, o.status AS ostatus, type(r2) AS orel",
        ds=dataset, key=key)
    if not recs:
        return {"nodes": [], "edges": [], "paths": []}
    me = f"v:{key}"
    vname = recs[0]["vname"] or key
    nodes: dict[str, dict] = {me: {"id": me, "label": "Vendor", "kind": "vendor",
                                   "status": recs[0]["vstatus"], "display": vname}}
    edges: dict[tuple, dict] = {}
    links: list[Link] = []
    for r in recs:
        label = r["label"]
        if label not in WEIGHTS:
            continue
        iid = _ident_id(label, r["value"])
        nodes.setdefault(iid, {"id": iid, "label": label, "kind": "identifier",
                               "display": _display(label, r["value"], r["display"],
                                                   r["masked"])})
        edges.setdefault((me, iid), {"source": me, "target": iid, "type": r["rel"]})
        if r["okey"] is None:
            continue
        oid = f"v:{r['okey']}"
        nodes.setdefault(oid, {"id": oid, "label": "Vendor", "kind": "vendor",
                               "status": r["ostatus"], "display": r["oname"] or r["okey"]})
        edges.setdefault((oid, iid), {"source": oid, "target": iid, "type": r["orel"]})
        links.append(_link(r))
    return {"nodes": list(nodes.values()), "edges": list(edges.values()),
            "paths": [path_summary(vname, x) for x in _sorted(links)]}
