"""Scenarios, evaluation set, seeds and build outputs.

Besides the briefed tests, `test_ground_truth_follows_from_rules` re-derives each vendor's
issue codes from the rules later stages implement (format, consistency, integrity,
sanctions, graph) so a scenario can't silently grow a second code.
"""
import hashlib
import io
import json
import re
import uuid
from datetime import date
from pathlib import Path

import pytest
from PIL import Image
from pypdf import PdfReader
from rapidfuzz import fuzz, process

from synth.build import build, registry_rows
from synth.documents import truth_for
from synth.scenarios import (
    BUILD_DATE,
    DEMO_IDS,
    E3_REPLY,
    FREE_MAIL_DOMAINS,
    GROUND_TRUTH,
    REGISTERED_AGENT_ADDRESS,
    SCENARIOS,
    SEED_VENDORS,
    WATCHLIST_PICKS,
)
from vte.checks.formats import (
    is_valid_eu_vat,
    is_valid_gstin,
    is_valid_iban,
    is_valid_ifsc,
    is_valid_indian_phone,
    is_valid_pan,
    is_valid_pincode,
    norm_id,
    pan_from_gstin,
)
from vte.checks.names import normalise_company as normalise
from vte.checks.sanctions import load_watchlist
from vte.models import DocType

TABLE = {
    "HP": ("APPROVED", []),
    "E1": ("REJECTED", ["SHARED_BANK_WITH_REJECTED"]),
    "E2A": ("APPROVED", []),
    "E2B": ("PENDING_VENDOR", ["BANK_ACCOUNT_NOT_IN_COMPANY_NAME"]),
    "E3": ("PENDING_VENDOR", ["DOC_MISSING"]),
    "E4": ("REJECTED", ["REGISTRY_GSTIN_MISMATCH", "EDIT_METADATA"]),
    "V07": ("REJECTED", ["GSTIN_CANCELLED"]),
    "V08": ("REJECTED", ["GSTIN_SUSPENDED"]),
    "V09": ("REJECTED", ["SANCTIONS_HIT"]),
    "V10": ("PENDING_STAFF", ["SANCTIONS_POSSIBLE"]),
    "V11": ("PENDING_VENDOR", ["DOC_STALE"]),
    "V12": ("PENDING_VENDOR", ["FIELD_INVALID", "FIELD_MISMATCH"]),
    "V13": ("PENDING_VENDOR", ["FIELD_INVALID"]),
    "V14": ("PENDING_VENDOR", ["FIELD_INVALID"]),
    "V15": ("APPROVED", []),
    "V16": ("PENDING_VENDOR", ["FIELD_INVALID"]),
    "V17": ("PENDING_STAFF", ["GRAPH_LINK_REVIEW"]),
    "V18": ("APPROVED", []),
    "V19": ("APPROVED", []),
    "V20": ("APPROVED", []),
    "V21": ("PENDING_STAFF", ["LOW_CONFIDENCE"]),
    "V22": ("PENDING_STAFF", ["EDIT_METADATA"]),
    "V23": ("PENDING_VENDOR", ["FIELD_MISMATCH"]),
    "V24": ("PENDING_VENDOR", ["DOC_MISSING"]),
    "V25": ("PENDING_STAFF", ["REGISTRY_NAME_PARTIAL"]),
}

HARD = {"GSTIN_CANCELLED", "GSTIN_SUSPENDED", "REGISTRY_GSTIN_MISMATCH", "SANCTIONS_HIT",
        "SHARED_BANK_WITH_REJECTED", "SHARED_PAN_WITH_REJECTED"}
VENDOR_ACTION = {"DOC_MISSING", "DOC_STALE", "DOC_UNREADABLE", "FIELD_INVALID",
                 "FIELD_MISMATCH", "BANK_ACCOUNT_NOT_IN_COMPANY_NAME", "NAME_MISMATCH"}
REQUIRED = {
    "IN": {DocType.GST_CERTIFICATE, DocType.PAN_CARD, DocType.BANK_PROOF,
           DocType.ADDRESS_PROOF},
    "EU": {DocType.VAT_CERTIFICATE, DocType.BANK_PROOF, DocType.ADDRESS_PROOF},
}
EDITING_SOFTWARE = ["photoshop", "gimp", "illustrator", "canva", "ilovepdf",
                    "pdf-xchange editor", "foxit phantompdf", "sejda"]
COMPANY_SUFFIXES = {"PVT", "PRIVATE", "LTD", "LIMITED", "LLP", "CO", "COMPANY", "INC"}
LOW_CONFIDENCE_BELOW = 0.6


# -- rule helpers (mirroring the PLAN's Task 13/19/20/26/27 interfaces) ------------------
def name_score(a: str, b: str) -> float:
    return fuzz.token_set_ratio(normalise(a), normalise(b))


def has_suffix(name: str) -> bool:
    return bool(set(re.sub(r"[^\w\s]", " ", name.upper()).split()) & COMPANY_SUFFIXES)


def looks_like_person(holder: str, legal: str, signatory: str) -> bool:
    return name_score(holder, signatory) >= 90 or (
        has_suffix(legal) and not has_suffix(holder) and 2 <= len(holder.split()) <= 4)


def _sanction_norms(name: str) -> list[str]:
    """Upper-case, punctuation stripped (both as space and deleted), spaces collapsed."""
    up = name.upper()
    return [" ".join(re.sub(r"[^\w\s]", " ", up).split()),
            " ".join(re.sub(r"[^\w\s]", "", up).split())]


@pytest.fixture(scope="module")
def watch_index():
    names = {}
    for e in load_watchlist():
        for n in [e.name, *e.aliases]:
            for key in _sanction_norms(n):
                names.setdefault(key, e)
    keys = list(names)
    return keys, names


def best_watch(name: str, watch_index) -> list[tuple[float, str, object]]:
    keys, entries = watch_index
    out = []
    for q in _sanction_norms(name):
        k, score, _ = process.extractOne(q, keys, scorer=fuzz.token_sort_ratio)
        out.append((score, k, entries[k]))
    return out


@pytest.fixture(scope="module")
def built(tmp_path_factory):
    out = tmp_path_factory.mktemp("build1")
    build(out_dir=out / "synth_out", data_dir=out / "data")
    return out


# -- briefed tests ----------------------------------------------------------------------
def test_all_25_ids_have_ground_truth(built):
    assert list(SCENARIOS) == list(TABLE)
    assert {k: (v["expected"], v["codes"]) for k, v in GROUND_TRUTH.items()} == TABLE
    written = json.loads((built / "synth_out" / "ground_truth.json").read_text("utf-8"))
    assert written == {k: {"expected": e, "codes": c} for k, (e, c) in TABLE.items()}
    assert DEMO_IDS == ["HP", "E1", "E2A", "E2B", "E3", "E4"]


def _seed(name):
    return next(s for s in SEED_VENDORS if s.name == name)


def test_e1_shares_bank_with_rejected_seed():
    apex = _seed("Apex Global Traders")
    assert apex.status == "REJECTED"
    assert apex.identifiers.bank_account.endswith("4417")
    e1 = SCENARIOS["E1"]
    assert (e1.bank_account, e1.ifsc) == (apex.identifiers.bank_account, apex.identifiers.ifsc)


def _cert(spec):
    doc = next(d for d in spec.docs if d.doc_type == DocType.GST_CERTIFICATE)
    return truth_for(doc, spec)


def test_e4_printed_gstin_differs_from_registry():
    e4 = SCENARIOS["E4"]
    printed = _cert(e4).fields["gstin"].value
    rows = [r for r in registry_rows() if r.pincode == e4.pincode
            and name_score(r.trade_name, e4.trade_name) >= 90]
    assert len(rows) == 1
    assert norm_id(rows[0].gstin) != norm_id(printed)
    assert is_valid_gstin(rows[0].gstin) and is_valid_gstin(printed)
    assert e4.gstin == printed  # form-vs-document passes
    assert next(d for d in e4.docs if d.doc_type == DocType.GST_CERTIFICATE).edited_with


FORM_FIELD = {"gstin": "gstin", "legal_name": "legal_name", "trade_name": "trade_name",
              "address": "address", "pincode": "pincode", "pan": "pan",
              "account_number": "bank_account", "ifsc": "ifsc", "iban": "iban",
              "account_holder_name": "account_holder_name", "vat_number": "vat_number",
              "country": "country"}


def test_hp_documents_consistent_with_form():
    hp = SCENARIOS["HP"]
    assert {d.doc_type for d in hp.docs} == REQUIRED["IN"]
    for d in hp.docs:
        assert not d.omit and not d.edited_with and d.blur == 0
        for k, f in truth_for(d, hp).fields.items():
            if k == "name":
                assert f.value.upper() == hp.legal_name.upper()
            elif k in FORM_FIELD and f.value is not None:
                assert f.value == getattr(hp, FORM_FIELD[k]), (d.doc_type, k)


def test_build_is_deterministic(built, tmp_path):
    build(out_dir=tmp_path / "synth_out", data_dir=tmp_path / "data")
    a = (built / "synth_out" / "truth_index.json").read_bytes()
    b = (tmp_path / "synth_out" / "truth_index.json").read_bytes()
    assert a == b
    assert (built / "data" / "gst_registry.csv").read_bytes() == \
        (tmp_path / "data" / "gst_registry.csv").read_bytes()


# -- ruling-mandated assertions ---------------------------------------------------------
def test_v09_is_exact_watchlist_entity(watch_index):
    v09 = SCENARIOS["V09"]
    entry = next(e for e in load_watchlist() if e.ref == WATCHLIST_PICKS["V09"])
    assert entry.kind == "entity" and v09.legal_name == entry.name
    for score, _, e in best_watch(v09.legal_name, watch_index):
        assert score == 100 and e.ref == entry.ref


def test_v10_signatory_near_matches_individual(watch_index):
    sig = SCENARIOS["V10"].signatory_name
    for score, key, e in best_watch(sig, watch_index):
        assert 85 <= score <= 91, score
        assert e.kind == "individual" and e.ref == WATCHLIST_PICKS["V10"]
        q = _sanction_norms(sig)[0].split()
        assert q[0] == key.split()[0]  # same first token: survives first-token blocking
        assert min(q) == min(key.split())


def test_no_other_name_near_watchlist(watch_index):
    names = []
    for sid, v in SCENARIOS.items():
        if sid != "V09":
            names.append(v.legal_name)
        if sid != "V10":
            names.append(v.signatory_name)
    names += [s.name for s in SEED_VENDORS] + [s.identifiers.signatory_name for s in SEED_VENDORS]
    for n in names:
        for score, key, _ in best_watch(n, watch_index):
            assert score < 85, (n, key, score)


def test_v25_registry_name_is_partial():
    v25 = SCENARIOS["V25"]
    row = next(r for r in registry_rows() if r.gstin == v25.gstin)
    assert 75 <= name_score(row.legal_name, v25.legal_name) <= 89


def test_registry_has_every_indian_vendor_with_status():
    rows = registry_rows()
    by_gstin = {r.gstin: r for r in rows}
    assert len(by_gstin) == len(rows)
    for sid, v in SCENARIOS.items():
        if v.is_india and sid not in ("E4", "V12"):
            assert by_gstin[v.gstin].status == v.registry_status
            cert = next(d for d in v.docs if d.doc_type == DocType.GST_CERTIFICATE)
            assert by_gstin[v.gstin].registered_on == cert.issued_on
    assert by_gstin[SCENARIOS["V07"].gstin].status == "Cancelled"
    assert by_gstin[SCENARIOS["V08"].gstin].status == "Suspended"
    v12_cert = _cert(SCENARIOS["V12"]).fields["gstin"].value
    assert by_gstin[v12_cert].status == "Active" and SCENARIOS["V12"].gstin not in by_gstin
    for s in SEED_VENDORS:
        if s.identifiers.gstin:
            assert s.identifiers.gstin in by_gstin


def test_reference_files(built):
    data = built / "data"
    agent = (data / "registered_agent_addresses.txt").read_text("utf-8").splitlines()
    address, pincode = REGISTERED_AGENT_ADDRESS
    assert agent == [f"{normalise(address)}|{pincode}"]
    users = [s for s in SEED_VENDORS if s.identifiers.address == address]
    assert len(users) == 3 and SCENARIOS["V18"].address == address
    free = (data / "free_mail_domains.txt").read_text("utf-8").splitlines()
    assert free == FREE_MAIL_DOMAINS and "gmail.com" in free
    gmail = [v for v in [*SCENARIOS.values(), *(s.identifiers for s in SEED_VENDORS)]
             if v.email.endswith("@gmail.com")]
    assert len(gmail) >= 4 and SCENARIOS["V19"].email.endswith("@gmail.com")


def test_output_tree(built):
    out = built / "synth_out"
    index = json.loads((out / "truth_index.json").read_text("utf-8"))
    for sid in DEMO_IDS:
        assert (out / "scenarios" / sid / "submission.json").exists()
    for sid, spec in SCENARIOS.items():
        folder = out / "eval" / sid
        sub = json.loads((folder / "submission.json").read_text("utf-8"))
        assert "docs" not in sub and "registry_status" not in sub
        assert sub["legal_name"] == spec.legal_name
        files = sorted(p.name for p in folder.iterdir() if p.name != "submission.json")
        assert sorted(sub["documents"]) == files
        assert len(files) == sum(not d.omit for d in spec.docs)
        for f in files:
            assert hashlib.sha256((folder / f).read_bytes()).hexdigest() in index
    reply = list((out / "scenarios" / "E3" / "reply").iterdir())
    assert len(reply) == 1
    assert hashlib.sha256(reply[0].read_bytes()).hexdigest() in index
    seeds = json.loads((out / "seed_vendors.json").read_text("utf-8"))
    assert len(seeds) >= 8 and {s["status"] for s in seeds} == {
        "APPROVED", "REJECTED", "UNDER_REVIEW"}
    generic = [f for sid in SCENARIOS for f in sub_docs(out, sid)
               if re.match(r"(scan|IMG|document|doc)[_\-( ]", f)]
    assert len(generic) >= 5


def sub_docs(out: Path, sid: str) -> list[str]:
    return json.loads((out / "eval" / sid / "submission.json").read_text("utf-8"))["documents"]


# -- oracle: derive every code from the rules -------------------------------------------
def _edited(data: bytes) -> bool:
    if data.startswith(b"%PDF"):
        meta = PdfReader(io.BytesIO(data)).metadata
        tools = f"{meta.get('/Producer', '')} {meta.get('/Creator', '')}".lower()
        mod, created = meta.modification_date, meta.creation_date
        late = bool(mod and created and (mod - created).total_seconds() > 86400)
        return late or any(s in tools for s in EDITING_SOFTWARE)
    soft = (Image.open(io.BytesIO(data)).info.get("Software") or "").lower()
    return any(s in soft for s in EDITING_SOFTWARE)


def _phone_key(p: str) -> str:
    return re.sub(r"\D", "", p)[-10:]


def _identifiers(v) -> dict[str, str]:
    ids = {"Phone": _phone_key(v.phone), "Signatory": normalise(v.signatory_name),
           "Address": f"{normalise(v.address)}|{v.pincode}"}
    if v.gstin:
        ids["GSTIN"] = norm_id(v.gstin)
    if v.pan:
        ids["PAN"] = norm_id(v.pan)
    ids["BankAccount"] = (f"{norm_id(v.ifsc)}:{norm_id(v.bank_account)}" if v.bank_account
                          else norm_id(v.iban))
    domain = v.email.rsplit("@", 1)[1].lower()
    if domain not in FREE_MAIL_DOMAINS:
        ids["EmailDomain"] = domain
    return ids


def expected_codes(sid, spec, folder: Path, rows, watch_index, extra_docs=()) -> set[str]:
    codes: set[str] = set()
    docs = {d.doc_type: d for d in [*spec.docs, *extra_docs] if not d.omit}
    region = "IN" if spec.is_india else "EU"
    if REQUIRED[region] - set(docs):
        codes.add("DOC_MISSING")
    assert set(docs) <= REQUIRED[region]
    truths = {t: truth_for(d, spec) for t, d in docs.items()}
    low = {t for t, x in truths.items()
           if any(f.confidence < LOW_CONFIDENCE_BELOW for f in x.fields.values())}
    if low:
        codes.add("LOW_CONFIDENCE")
    usable = {t: {k: f.value for k, f in x.fields.items()}
              for t, x in truths.items() if t not in low}

    # format
    if spec.is_india:
        ok = [is_valid_gstin(spec.gstin), is_valid_pan(spec.pan),
              pan_from_gstin(spec.gstin) == norm_id(spec.pan), is_valid_ifsc(spec.ifsc),
              is_valid_indian_phone(spec.phone), is_valid_pincode(spec.pincode)]
    else:
        ok = [is_valid_eu_vat(spec.vat_number, spec.country), is_valid_iban(spec.iban)]
        assert not spec.phone.startswith("+91")
    if not all(ok):
        codes.add("FIELD_INVALID")

    # consistency: exact identifier pairs
    exact = ([(DocType.GST_CERTIFICATE, "gstin"), (DocType.PAN_CARD, "pan"),
              (DocType.BANK_PROOF, "account_number"), (DocType.BANK_PROOF, "ifsc")]
             if spec.is_india else
             [(DocType.VAT_CERTIFICATE, "vat_number"), (DocType.BANK_PROOF, "iban")])
    exact.append((DocType.ADDRESS_PROOF, "pincode"))
    for t, field in exact:
        if t in usable:
            printed = usable[t][field]
            assert printed is not None, (sid, t, field)
            if norm_id(printed) != norm_id(getattr(spec, FORM_FIELD[field])):
                codes.add("FIELD_MISMATCH")
    for t, field in [(DocType.GST_CERTIFICATE, "legal_name"),
                     (DocType.VAT_CERTIFICATE, "legal_name"), (DocType.ADDRESS_PROOF, "address")]:
        if t in usable and name_score(usable[t][field], getattr(spec, field)) < 90:
            codes.add(f"FUZZY_MISMATCH:{field}")  # never expected

    # account holder (form value; the printed one must agree)
    holders = [spec.account_holder_name]
    if DocType.BANK_PROOF in usable:
        holders.append(usable[DocType.BANK_PROOF]["account_holder_name"])
    for h in holders:
        if looks_like_person(h, spec.legal_name, spec.signatory_name):
            codes.add("BANK_ACCOUNT_NOT_IN_COMPANY_NAME")
        elif name_score(h, spec.legal_name) < 90:
            codes.add("NAME_PARTIAL_MATCH" if name_score(h, spec.legal_name) >= 75
                      else "NAME_MISMATCH")

    # registry (India): skipped when the form GSTIN itself is malformed
    if spec.is_india and is_valid_gstin(spec.gstin):
        row = next((r for r in rows if norm_id(r.gstin) == norm_id(spec.gstin)), None)
        if row is None:
            codes.add("GSTIN_NOT_IN_REGISTRY")
        else:
            codes |= {"Cancelled": {"GSTIN_CANCELLED"},
                      "Suspended": {"GSTIN_SUSPENDED"}}.get(row.status, set())
            if name_score(row.legal_name, spec.legal_name) < 90:
                codes.add("REGISTRY_NAME_PARTIAL")

    # address proof age
    if DocType.ADDRESS_PROOF in usable and \
            (BUILD_DATE - docs[DocType.ADDRESS_PROOF].issued_on).days > 90:
        codes.add("DOC_STALE")

    # integrity: metadata on the real files, registry GSTIN by name + pincode
    for f in folder.iterdir():
        if f.name != "submission.json" and f.is_file() and _edited(f.read_bytes()):
            codes.add("EDIT_METADATA")
    if spec.is_india and DocType.GST_CERTIFICATE in usable:
        printed = norm_id(usable[DocType.GST_CERTIFICATE]["gstin"])
        cands = {norm_id(r.gstin) for r in rows if r.pincode == spec.pincode and any(
            name_score(a, b) >= 90 for a in (spec.trade_name, spec.legal_name)
            for b in (r.trade_name, r.legal_name))}
        assert cands <= {printed} or printed not in cands, (sid, cands)  # unambiguous
        if cands and printed not in cands:
            codes.add("REGISTRY_GSTIN_MISMATCH")

    # sanctions
    for name in (spec.legal_name, spec.signatory_name):
        scores = {s for s, _, _ in best_watch(name, watch_index)}
        bands = {"hit" if s >= 92 else "possible" if s >= 85 else "ok" for s in scores}
        assert len(bands) == 1, (name, scores)
        codes |= {"hit": {"SANCTIONS_HIT"}, "possible": {"SANCTIONS_POSSIBLE"}}.get(
            bands.pop(), set())

    # graph: links to seeds by status; scenario vendors must not link to each other
    mine = _identifiers(spec)
    for s in SEED_VENDORS:
        theirs = _identifiers(s.identifiers)
        for label, value in mine.items():
            if theirs.get(label) != value:
                continue
            if label in ("BankAccount", "PAN") and s.status == "REJECTED":
                codes.add(f"SHARED_{'BANK' if label == 'BankAccount' else 'PAN'}_WITH_REJECTED")
            elif label in ("BankAccount", "PAN", "GSTIN", "Signatory", "Phone"):
                codes.add("GRAPH_LINK_REVIEW")
    for other_id, other in SCENARIOS.items():
        if other_id != sid:
            theirs = _identifiers(other)
            shared = {k for k, v in mine.items() if theirs.get(k) == v}
            assert not shared, (sid, other_id, shared)
    return codes


def decide(codes: set[str]) -> str:
    if codes & HARD:
        return "REJECTED"
    if codes & VENDOR_ACTION:
        return "PENDING_VENDOR"
    return "PENDING_STAFF" if codes else "APPROVED"


def test_ground_truth_follows_from_rules(built, watch_index):
    rows = registry_rows()
    for sid, spec in SCENARIOS.items():
        codes = expected_codes(sid, spec, built / "synth_out" / "eval" / sid, rows, watch_index)
        assert codes == set(TABLE[sid][1]), sid
        assert decide(codes) == TABLE[sid][0], sid


def test_e3_reply_resolves(built, watch_index):
    e3 = SCENARIOS["E3"]
    assert E3_REPLY.doc_type == DocType.ADDRESS_PROOF and not E3_REPLY.omit
    assert any(d.doc_type == DocType.ADDRESS_PROOF and d.omit for d in e3.docs)
    folder = built / "synth_out" / "scenarios" / "E3"
    codes = expected_codes("E3", e3, folder, registry_rows(), watch_index, [E3_REPLY])
    assert codes == set()
    assert (BUILD_DATE - E3_REPLY.issued_on).days <= 30


def test_build_date():
    assert BUILD_DATE == date(2026, 11, 27)


# -- reset_demo (integration) -----------------------------------------------------------
async def test_reset_demo_deletes_only_demo_runs(pg):
    from scripts.reset_demo import reset_demo

    demo, ev = uuid.uuid4(), uuid.uuid4()
    async with pg.connection() as conn:
        for rid, ds in ((demo, "demo"), (ev, "eval")):
            await conn.execute(
                "INSERT INTO runs (id, dataset, vendor_key, status, submission) "
                "VALUES (%s, %s, 'k', 'APPROVED', '{}')", (rid, ds))
            await conn.execute("INSERT INTO run_events (run_id, type) VALUES (%s, 'run_started')",
                               (rid,))
    counts = await reset_demo(pg)
    assert counts["runs"] == 1 and counts["run_events"] == 1
    async with pg.connection() as conn:
        cur = await conn.execute("SELECT id FROM runs")
        assert [r[0] for r in await cur.fetchall()] == [ev]
        cur = await conn.execute("SELECT run_id FROM run_events")
        assert [r[0] for r in await cur.fetchall()] == [ev]
