"""Write every synthetic output from the scenario data (seed 20261127).

    python -m synth.build        (from api/)

Outputs under `synth_out/`: `scenarios/<ID>/` (demo scenarios, plus `E3/reply/`),
`eval/<ID>/` (all 25), each with `submission.json` and the uploaded documents;
`truth_index.json` ({sha256: Extraction} for every document), `ground_truth.json`,
`seed_vendors.json`. Under `vte/data/`: `gst_registry.csv`,
`registered_agent_addresses.txt`, `free_mail_domains.txt`.
"""
import hashlib
import json
import re
import shutil
from pathlib import Path
from types import SimpleNamespace

from synth.documents import render, truth_for
from synth.registry import RegistryRow, build_registry, write_registry_csv
from synth.scenarios import (
    DEMO_IDS,
    E3_REPLY,
    FREE_MAIL_DOMAINS,
    GROUND_TRUTH,
    REGISTERED_AGENT_ADDRESS,
    REGISTRY_EXTRA,
    REGISTRY_OVERRIDES,
    SCENARIOS,
    SEED_VENDORS,
)
from synth.vendors import DocSpec, VendorSpec
from vte.models import DocType

API_DIR = Path(__file__).resolve().parent.parent
OUT_DIR = API_DIR / "synth_out"
DATA_DIR = API_DIR / "vte" / "data"

# Same normalisation as Task 13's normalise_company (graph address values use it too).
_DROP = {"PVT", "PRIVATE", "LTD", "LIMITED", "LLP", "CO", "COMPANY", "INC", "MS", "M/S", "THE"}


def normalise(text: str) -> str:
    """Upper-case, & -> AND, punctuation -> space, drop company-form tokens, collapse spaces."""
    s = re.sub(r"[^\w\s]", " ", (text or "").upper().replace("&", " AND "))
    return " ".join(t for t in s.split() if t not in _DROP)


def registry_rows() -> list[RegistryRow]:
    """Registry rows for every Indian scenario and seed vendor, tweaks applied, plus filler."""
    inputs: list = []
    for sid, spec in SCENARIOS.items():
        if spec.is_india:
            cert = next((d for d in spec.docs if d.doc_type == DocType.GST_CERTIFICATE), None)
            row = {"gstin": spec.gstin, "legal_name": spec.legal_name,
                   "trade_name": spec.trade_name, "address": spec.address,
                   "pincode": spec.pincode, "registry_status": spec.registry_status,
                   "registered_on": cert.issued_on if cert else None}
            inputs.append(SimpleNamespace(**(row | REGISTRY_OVERRIDES.get(sid, {}))))
    inputs += [SimpleNamespace(**row) for row in REGISTRY_EXTRA]
    inputs += [SimpleNamespace(gstin=s.identifiers.gstin, legal_name=s.name, trade_name=s.name,
                               address=s.identifiers.address, pincode=s.identifiers.pincode,
                               registry_status="Active")
               for s in SEED_VENDORS if s.identifiers.gstin]
    return build_registry(inputs)


def submission(spec: VendorSpec) -> dict:
    """The form as the API receives it, plus the uploaded filenames."""
    form = spec.model_dump(mode="json", exclude={"docs", "registry_status"}, exclude_none=True)
    form["documents"] = [d.filename for d in spec.docs if not d.omit]
    return form


def _rendered(spec: VendorSpec, docs: list[DocSpec], index: dict) -> dict[str, bytes]:
    files: dict[str, bytes] = {}
    for d in docs:
        if d.omit:
            continue
        if not d.filename or not d.filename.lower().endswith("." + d.fmt):
            raise ValueError(f"{spec.legal_name}: bad filename {d.filename!r} for {d.fmt}")
        if d.filename in files:
            raise ValueError(f"{spec.legal_name}: duplicate filename {d.filename!r}")
        data = render(d, spec)
        files[d.filename] = data
        index[hashlib.sha256(data).hexdigest()] = truth_for(d, spec).model_dump(mode="json")
    return files


def _write_folder(folder: Path, files: dict[str, bytes], sub: dict | None = None) -> None:
    folder.mkdir(parents=True, exist_ok=True)
    for name, data in files.items():
        (folder / name).write_bytes(data)
    if sub is not None:
        _write_json(folder / "submission.json", sub)


def _write_json(path: Path, obj) -> None:
    path.write_text(json.dumps(obj, indent=2, ensure_ascii=False) + "\n", encoding="utf-8",
                    newline="\n")


def build(out_dir: Path = OUT_DIR, data_dir: Path = DATA_DIR) -> None:
    out_dir, data_dir = Path(out_dir), Path(data_dir)
    for sub in ("scenarios", "eval"):
        shutil.rmtree(out_dir / sub, ignore_errors=True)
    index: dict[str, dict] = {}
    for sid, spec in SCENARIOS.items():
        files = _rendered(spec, spec.docs, index)
        sub = submission(spec)
        _write_folder(out_dir / "eval" / sid, files, sub)
        if sid in DEMO_IDS:
            _write_folder(out_dir / "scenarios" / sid, files, sub)
    reply = _rendered(SCENARIOS["E3"], [E3_REPLY], index)
    _write_folder(out_dir / "scenarios" / "E3" / "reply", reply)

    _write_json(out_dir / "truth_index.json", dict(sorted(index.items())))
    _write_json(out_dir / "ground_truth.json", GROUND_TRUTH)
    _write_json(out_dir / "seed_vendors.json", [s.model_dump(mode="json") for s in SEED_VENDORS])

    data_dir.mkdir(parents=True, exist_ok=True)
    write_registry_csv(registry_rows(), data_dir / "gst_registry.csv")
    address, pincode = REGISTERED_AGENT_ADDRESS
    (data_dir / "registered_agent_addresses.txt").write_text(
        f"{normalise(address)}|{pincode}\n", encoding="utf-8", newline="\n")
    (data_dir / "free_mail_domains.txt").write_text(
        "\n".join(FREE_MAIL_DOMAINS) + "\n", encoding="utf-8", newline="\n")


def main() -> None:
    build()
    n_docs = len(json.loads((OUT_DIR / "truth_index.json").read_text("utf-8")))
    print(f"wrote {len(SCENARIOS)} eval vendors ({len(DEMO_IDS)} demo scenarios), "
          f"{n_docs} documents, {len(SEED_VENDORS)} seeds -> {OUT_DIR}")
    print(f"wrote registry and reference lists -> {DATA_DIR}")


if __name__ == "__main__":
    main()
