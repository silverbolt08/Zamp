import pytest

from vte.graphdb.weights import REGISTERED_AGENT_ADDRESS_WEIGHT, WEIGHTS
from vte.graphdb.writer import identifiers, seed, seed_if_empty, set_vendor_status, upsert_vendor

DS = "test"

SUB = {
    "legal_name": "Kaveri Spices Pvt Ltd", "gstin": "27AAACK1234F1Z5", "pan": "AAACK1234F",
    "bank_account": "1234 5678 9012", "ifsc": "hdfc0001234", "address": "12 MG Road, Pune",
    "pincode": "411001", "phone": "+91 98220 41736", "email": "Accounts@Kaveri.example",
    "signatory_name": "Anil Kumar",
}


async def _count(neo, cypher, **params):
    recs, _, _ = await neo.execute_query(cypher, params)
    return recs[0][0]


def test_identifier_values():
    ids = {i.label: i for i in identifiers(SUB)}
    assert ids["BankAccount"].value == "HDFC0001234:123456789012"
    assert ids["BankAccount"].display == "****9012"
    assert ids["PAN"].value == "AAACK1234F"
    assert ids["Phone"].value == "9822041736" and ids["Phone"].display == "+91 98220 41736"
    assert ids["EmailDomain"].value == "kaveri.example"
    assert ids["Address"].value.endswith("|411001")
    assert ids["Signatory"].value == "ANIL KUMAR"


def test_eu_identifiers_and_empty_skipped():
    ids = identifiers({"iban": "DE89 3704 0044 0532 0130 00", "vat_number": "DE123456789",
                       "email": "x@gmail.com", "phone": ""})
    labels = {i.label: i for i in ids}
    assert labels["BankAccount"].value == "DE89370400440532013000"
    assert labels["BankAccount"].display == "****3000"
    assert "EmailDomain" not in labels and "Phone" not in labels and "PAN" not in labels


def test_weights():
    assert WEIGHTS["BankAccount"] == 1.0 and REGISTERED_AGENT_ADDRESS_WEIGHT == 0.1


async def test_resubmission_updates_same_vendor(neo):
    k1 = await upsert_vendor(neo, DS, SUB, "run-1", "UNDER_REVIEW")
    k2 = await upsert_vendor(neo, DS, SUB, "run-2", "APPROVED")
    assert k1 == k2
    assert await _count(neo, "MATCH (v:Vendor {dataset:'test'}) RETURN count(v)") == 1
    recs, _, _ = await neo.execute_query(
        "MATCH (v:Vendor {dataset:'test', key:$k}) RETURN v.status, v.run_id, v.name", {"k": k1})
    assert tuple(recs[0]) == ("APPROVED", "run-2", "Kaveri Spices Pvt Ltd")
    assert await _count(neo, "MATCH (:Vendor {dataset:'test'})-[r]->() RETURN count(r)") == 7


async def test_changed_bank_detaches_old_account(neo):
    await upsert_vendor(neo, DS, SUB, "r1", "UNDER_REVIEW")
    await upsert_vendor(neo, DS, {**SUB, "bank_account": "999988887777"}, "r2", "UNDER_REVIEW")
    recs, _, _ = await neo.execute_query(
        "MATCH (:Vendor {dataset:'test'})-[:PAYS_TO]->(b:BankAccount) RETURN b.value, b.masked")
    assert [tuple(r) for r in recs] == [("HDFC0001234:999988887777", "****7777")]
    assert await _count(neo, "MATCH (b:BankAccount {dataset:'test'}) RETURN count(b)") == 1


async def test_shared_identifier_survives_other_vendor_change(neo):
    other = {**SUB, "legal_name": "Other Co", "gstin": "27AAACO1234F1Z5"}
    await upsert_vendor(neo, DS, SUB, "r1", "UNDER_REVIEW")
    await upsert_vendor(neo, DS, other, "r2", "UNDER_REVIEW")
    await upsert_vendor(neo, DS, {**SUB, "bank_account": "111122223333"}, "r3", "UNDER_REVIEW")
    recs, _, _ = await neo.execute_query(
        "MATCH (v:Vendor {dataset:'test'})-[:PAYS_TO]->(b:BankAccount) "
        "RETURN v.name, b.value ORDER BY v.name")
    assert [tuple(r) for r in recs] == [("Kaveri Spices Pvt Ltd", "HDFC0001234:111122223333"),
                                        ("Other Co", "HDFC0001234:123456789012")]


async def test_free_mail_domain_not_linked(neo):
    await upsert_vendor(neo, DS, {**SUB, "email": "someone@gmail.com"}, "r1", "UNDER_REVIEW")
    assert await _count(neo, "MATCH (n:EmailDomain {dataset:'test'}) RETURN count(n)") == 0


async def test_registered_agent_address_flagged(neo):
    sub = {**SUB, "address": "Office 1204, Trade Centre, Bandra Kurla Complex, Mumbai, "
                             "Maharashtra", "pincode": "400051"}
    await upsert_vendor(neo, DS, sub, "r1", "UNDER_REVIEW")
    assert await _count(
        neo, "MATCH (a:Address {dataset:'test'}) RETURN a.registered_agent") is True


async def test_no_key_raises(neo):
    with pytest.raises(ValueError):
        await upsert_vendor(neo, DS, {}, "r1", "UNDER_REVIEW")


async def test_set_vendor_status(neo):
    k = await upsert_vendor(neo, DS, SUB, "r1", "UNDER_REVIEW")
    await set_vendor_status(neo, DS, k, "REJECTED")
    assert await _count(
        neo, "MATCH (v:Vendor {dataset:'test'}) RETURN v.status") == "REJECTED"


async def _status(neo, key):
    return await _count(neo, "MATCH (v:Vendor {dataset:'test', key:$k}) RETURN v.status", k=key)


async def test_rejection_is_sticky_until_a_terminal_decision(neo):
    k = await upsert_vendor(neo, DS, SUB, "r1", "UNDER_REVIEW")
    await set_vendor_status(neo, DS, k, "REJECTED")
    await upsert_vendor(neo, DS, SUB, "r2", "UNDER_REVIEW")  # resubmission
    assert await _status(neo, k) == "REJECTED"
    for pending in ("PENDING_STAFF", "PENDING_VENDOR", "UNDER_REVIEW"):
        await set_vendor_status(neo, DS, k, pending)
        assert await _status(neo, k) == "REJECTED"
    await set_vendor_status(neo, DS, k, "APPROVED")  # e.g. staff overturned the rejection
    assert await _status(neo, k) == "APPROVED"
    await set_vendor_status(neo, DS, k, "PENDING_STAFF")  # only REJECTED is sticky
    assert await _status(neo, k) == "PENDING_STAFF"


async def test_seed_is_idempotent(neo):
    await seed(neo, DS)
    n1 = await _count(neo, "MATCH (n {dataset:'test'}) RETURN count(n)")
    v1 = await _count(neo, "MATCH (v:Vendor {dataset:'test'}) RETURN count(v)")
    await seed(neo, DS)
    assert await _count(neo, "MATCH (n {dataset:'test'}) RETURN count(n)") == n1
    assert v1 > 0
    assert await _count(
        neo, "MATCH (v:Vendor {dataset:'test', status:'REJECTED'}) RETURN count(v)") >= 1


async def test_seed_if_empty_only_when_empty(neo):
    assert await seed_if_empty(neo, DS) is True
    await set_vendor_status(neo, DS, (await neo.execute_query(
        "MATCH (v:Vendor {dataset:'test'}) RETURN v.key LIMIT 1"))[0][0][0], "REJECTED")
    assert await seed_if_empty(neo, DS) is False


def test_demo_reset_503_without_graph(client):
    client.app.state.pool = object()
    client.app.state.driver = None
    assert client.post("/api/demo/reset").status_code == 503


async def test_e1_shares_bank_node_with_seeded_apex(neo):
    from synth.scenarios import SEED_VENDORS

    apex = next(v for v in SEED_VENDORS if v.name == "Apex Global Traders")
    await seed(neo, DS)
    sub = {**SUB, "bank_account": apex.identifiers.bank_account, "ifsc": apex.identifiers.ifsc}
    await upsert_vendor(neo, DS, sub, "r-e1", "UNDER_REVIEW")
    recs, _, _ = await neo.execute_query(
        "MATCH (b:BankAccount {dataset:'test'})<-[:PAYS_TO]-(v:Vendor) "
        "WITH b, collect(v.name) AS names WHERE size(names) = 2 RETURN count(b), names")
    assert recs[0][0] == 1
    assert "Apex Global Traders" in recs[0][1] and "Kaveri Spices Pvt Ltd" in recs[0][1]


async def test_seed_if_empty_repairs_partial_seed(neo):
    from synth.scenarios import SEED_VENDORS

    await seed(neo, DS)
    await neo.execute_query(
        "MATCH (v:Vendor {dataset:'test', status:'REJECTED'}) WITH v LIMIT 1 DETACH DELETE v")
    assert await seed_if_empty(neo, DS) is True
    assert await _count(neo, "MATCH (v:Vendor {dataset:'test'}) RETURN count(v)") == len(
        SEED_VENDORS)
    assert await seed_if_empty(neo, DS) is False


async def test_rekey_vendor_renames_detaches_or_keeps(neo):
    """R36: a reply that changes the vendor key moves only this run's node; it never merges
    into another node and never touches a REJECTED one."""
    from vte.graphdb.writer import rekey_vendor
    from vte.identity import vendor_key

    fixed = {**SUB, "gstin": "27AAACK1234F1Z6"}
    old, new = vendor_key(SUB), vendor_key(fixed)

    await upsert_vendor(neo, DS, SUB, "run-1", "UNDER_REVIEW")
    assert await rekey_vendor(neo, DS, old, new, "run-other") == "none"  # not this run's
    assert await rekey_vendor(neo, DS, old, new, "run-1") == "renamed"
    await upsert_vendor(neo, DS, fixed, "run-1", "UNDER_REVIEW")
    assert await _count(neo, "MATCH (v:Vendor {dataset: $ds}) RETURN count(v)", ds=DS) == 1
    assert await _count(neo, "MATCH (:Vendor {dataset: $ds})-[:HAS_GSTIN]->(g) "
                             "RETURN count(g)", ds=DS) == 1  # the old GSTIN was detached

    # the new key is already taken by another node: strip and drop this run's old node
    await upsert_vendor(neo, DS, SUB, "run-2", "UNDER_REVIEW")
    assert await rekey_vendor(neo, DS, old, new, "run-2") == "detached"
    assert await _count(neo, "MATCH (v:Vendor {dataset: $ds, key: $k}) RETURN count(v)",
                        ds=DS, k=old) == 0
    assert await _count(neo, "MATCH (v:Vendor {dataset: $ds, key: $k}) RETURN count(v)",
                        ds=DS, k=new) == 1

    # a REJECTED node is never renamed or stripped
    await upsert_vendor(neo, DS, SUB, "run-3", "UNDER_REVIEW")
    await set_vendor_status(neo, DS, old, "REJECTED")
    assert await rekey_vendor(neo, DS, old, vendor_key({**SUB, "gstin": "27AAACK1234F1Z7"}),
                              "run-3") == "kept"
    assert await _count(neo, "MATCH (v:Vendor {dataset: $ds, key: $k})-->() RETURN count(*)",
                        ds=DS, k=old) > 0
