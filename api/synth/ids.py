"""Deterministic generators for syntactically valid identifiers. `rng` is random.Random."""
import random
import string

from vte.checks.formats import IBAN_LENGTHS, gstin_check_char, iban_mod97

_UP = string.ascii_uppercase
_DIG = string.digits


def _pick(rng: random.Random, alphabet: str, n: int) -> str:
    return "".join(rng.choice(alphabet) for _ in range(n))


def make_pan(rng: random.Random, entity: str = "C") -> str:
    """PAN: 3 letters + entity type (C company, P person, F firm) + surname letter + 4 digits + letter."""
    return _pick(rng, _UP, 3) + entity + _pick(rng, _UP, 1) + _pick(rng, _DIG, 4) + _pick(rng, _UP, 1)


def make_gstin(rng: random.Random, state_code: str, pan: str, entity_no: str = "1") -> str:
    first14 = f"{state_code}{pan}{entity_no}Z"
    return first14 + gstin_check_char(first14)


def make_ifsc(rng: random.Random, bank_code: str) -> str:
    return bank_code + "0" + _pick(rng, _UP + _DIG, 6)


def make_account_number(rng: random.Random) -> str:
    return _pick(rng, _DIG, rng.randint(11, 14))


def make_iban(rng: random.Random, country: str) -> str:
    if country == "DE":
        bban = _pick(rng, _DIG, 18)
    elif country == "FR":
        bban = _pick(rng, _DIG, 10) + _pick(rng, _UP + _DIG, 11) + _pick(rng, _DIG, 2)
    elif country == "NL":
        bban = _pick(rng, _UP, 4) + _pick(rng, _DIG, 10)
    else:
        raise ValueError(f"unsupported IBAN country {country}")
    check = 98 - iban_mod97(f"{country}00{bban}")
    iban = f"{country}{check:02d}{bban}"
    assert len(iban) == IBAN_LENGTHS[country]
    return iban
