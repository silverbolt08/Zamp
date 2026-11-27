import random
from datetime import date

from synth.ids import make_account_number, make_gstin, make_iban, make_ifsc, make_pan
from synth.registry import RegistryRow, build_registry, load_registry, write_registry_csv
from vte.checks.formats import (
    is_valid_gstin,
    is_valid_iban,
    is_valid_ifsc,
    is_valid_pan,
    pan_from_gstin,
)


def _gen(seed):
    rng = random.Random(seed)
    out = []
    for i in range(200):
        pan = make_pan(rng, "CPF"[i % 3])
        out.append((pan, make_gstin(rng, "27", pan), make_iban(rng, ["DE", "FR", "NL"][i % 3]),
                    make_ifsc(rng, "HDFC"), make_account_number(rng)))
    return out


def test_generated_ids_validate():
    rows = _gen(1)
    for pan, gstin, iban, ifsc, acct in rows:
        assert is_valid_pan(pan)
        assert is_valid_gstin(gstin)
        assert pan_from_gstin(gstin) == pan
        assert is_valid_iban(iban)
        assert is_valid_ifsc(ifsc)
        assert 11 <= len(acct) <= 14 and acct.isdigit()
    assert _gen(1) == rows
    assert _gen(2) != rows


def test_iban_lengths_and_pan_entity():
    rng = random.Random(3)
    assert [len(make_iban(rng, c)) for c in ("DE", "FR", "NL")] == [22, 27, 18]
    assert make_pan(rng)[3] == "C" and make_pan(rng, "P")[3] == "P"


class V:
    def __init__(self, gstin, name):
        self.gstin, self.legal_name, self.trade_name = gstin, name, name
        self.address, self.pincode = "1 MG Road, Bengaluru, Karnataka", "560001"


def test_registry_roundtrip(tmp_path):
    rng = random.Random(9)
    pan = make_pan(rng)
    g = make_gstin(rng, "29", pan)
    rows = build_registry([V(g, "Acme Pvt Ltd")])
    assert 55 <= len(rows) <= 65
    assert rows[0].gstin == g and rows[0].status == "Active" and rows[0].state_code == "29"
    assert all(is_valid_gstin(r.gstin) for r in rows)
    assert len({r.gstin for r in rows}) == len(rows)
    assert build_registry([V(g, "Acme Pvt Ltd")]) == rows
    p = tmp_path / "reg.csv"
    write_registry_csv(rows, p)
    back = load_registry(p)
    assert back == rows and isinstance(back[0], RegistryRow)
    assert isinstance(back[0].registered_on, date)
