"""Mock GST registry: rows for the supplied vendors plus deterministic filler."""
import csv
import random
from datetime import date, timedelta
from pathlib import Path
from typing import Literal

from pydantic import BaseModel

from synth.ids import make_gstin, make_pan

SEED = 20261127
TARGET_ROWS = 60
COLUMNS = ["gstin", "legal_name", "trade_name", "status", "address", "pincode",
           "state_code", "registered_on"]

# state_code, state, [(city, pincode prefix)]
_STATES = [
    ("27", "Maharashtra", [("Mumbai", "4000"), ("Pune", "4110"), ("Nagpur", "4400")]),
    ("29", "Karnataka", [("Bengaluru", "5600"), ("Mysuru", "5700")]),
    ("07", "Delhi", [("New Delhi", "1100")]),
    ("33", "Tamil Nadu", [("Chennai", "6000"), ("Coimbatore", "6410")]),
    ("24", "Gujarat", [("Ahmedabad", "3800"), ("Surat", "3950")]),
    ("36", "Telangana", [("Hyderabad", "5000")]),
    ("19", "West Bengal", [("Kolkata", "7000")]),
    ("09", "Uttar Pradesh", [("Lucknow", "2260"), ("Noida", "2013")]),
]
_STREETS = ["MG Road", "Station Road", "Industrial Area Phase 2", "Link Road", "Ring Road",
            "Nehru Nagar", "Gandhi Marg", "Commercial Street"]
_NAME_A = ["Shree", "Bharat", "Sai", "Ganga", "Kaveri", "Narmada", "Om", "Lakshmi", "Veer",
           "Tirupati", "Ananta", "Surya", "Himalaya", "Deccan", "Malabar"]
_NAME_B = ["Traders", "Enterprises", "Logistics", "Industries", "Textiles", "Foods",
           "Engineering Works", "Pharma", "Packaging", "Electricals", "Agro", "Infotech"]
_SUFFIX = ["Pvt Ltd", "LLP", "& Sons", "Pvt Ltd", "Co"]


class RegistryRow(BaseModel):
    gstin: str
    legal_name: str
    trade_name: str
    status: Literal["Active", "Cancelled", "Suspended"]
    address: str
    pincode: str
    state_code: str
    registered_on: date


def build_registry(vendors: list) -> list[RegistryRow]:
    rng = random.Random(SEED)
    rows: list[RegistryRow] = []
    for v in vendors:
        rows.append(RegistryRow(
            gstin=v.gstin, legal_name=v.legal_name, trade_name=v.trade_name,
            status=getattr(v, "registry_status", None) or "Active",
            address=v.address, pincode=v.pincode, state_code=v.gstin[:2],
            registered_on=getattr(v, "registered_on", None)
            or date(2017, 7, 1) + timedelta(days=rng.randint(0, 2500)),
        ))
    seen = {r.gstin for r in rows}
    while len(rows) < TARGET_ROWS:
        code, state, cities = rng.choice(_STATES)
        city, pin_prefix = rng.choice(cities)
        pincode = pin_prefix + f"{rng.randint(1, 99):02d}"
        base = f"{rng.choice(_NAME_A)} {rng.choice(_NAME_B)}"
        legal = f"{base} {rng.choice(_SUFFIX)}"
        gstin = make_gstin(rng, code, make_pan(rng, rng.choice("CCCFP")))
        if gstin in seen:
            continue
        seen.add(gstin)
        rows.append(RegistryRow(
            gstin=gstin, legal_name=legal, trade_name=base,
            status=rng.choices(["Active", "Cancelled", "Suspended"], [8, 1, 1])[0],
            address=f"{rng.randint(1, 250)}, {rng.choice(_STREETS)}, {city}, {state}",
            pincode=pincode, state_code=code,
            registered_on=date(2017, 7, 1) + timedelta(days=rng.randint(0, 3000)),
        ))
    return rows


def write_registry_csv(rows: list[RegistryRow], path: str | Path) -> None:
    with open(path, "w", newline="", encoding="utf-8") as f:
        w = csv.DictWriter(f, fieldnames=COLUMNS)
        w.writeheader()
        for r in rows:
            w.writerow(r.model_dump(mode="json"))


def load_registry(path: str | Path) -> list[RegistryRow]:
    with open(path, newline="", encoding="utf-8") as f:
        return [RegistryRow(**row) for row in csv.DictReader(f)]
