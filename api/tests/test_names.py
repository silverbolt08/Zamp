import pytest

from vte.checks.names import (
    PASS_AT,
    REVIEW_AT,
    has_company_suffix,
    looks_like_person,
    name_score,
    normalise_company,
)


def test_thresholds():
    assert (PASS_AT, REVIEW_AT) == (90, 75)


def test_suffix_variants_score_100():
    assert name_score("Sharma Traders Pvt Ltd", "SHARMA TRADERS PRIVATE LIMITED") == 100


def test_normalise_company():
    assert normalise_company("M/S. Gupta & Sons Pvt. Ltd.") == "GUPTA AND SONS"
    assert normalise_company("M.S. Rao Traders") == "RAO TRADERS"
    assert normalise_company("Rao Traders PVT.LTD") == "RAO TRADERS"
    assert normalise_company("The Indus Co.") == "INDUS"
    assert normalise_company("München Logistik GmbH") == "MÜNCHEN LOGISTIK GMBH"
    assert normalise_company("  a   b  ") == "A B"
    assert normalise_company(None) == ""


def test_name_score_is_int_and_floors():
    s = name_score("Saraswati Educational Publishers Pvt Ltd", "Saraswati Edu Publishers")
    assert isinstance(s, int)
    assert name_score("Alpha Foods", "Zeta Motors") < REVIEW_AT


def test_has_company_suffix():
    assert has_company_suffix("Verma Packaging Pvt. Ltd.")
    assert has_company_suffix("Acme LLP")
    assert not has_company_suffix("Anil Kumar Verma")
    assert not has_company_suffix("M/S Anil Verma")  # M/S, THE are prefixes, not suffixes


def test_looks_like_person():
    assert looks_like_person("Rajesh Kumar Sharma", "Sharma Traders Pvt Ltd", "Rajesh Kumar Sharma")
    # holder is a person but not the signatory: suffix rule
    assert looks_like_person("Anil Kumar Verma", "Verma Packaging Pvt Ltd", "Someone Else")
    assert not looks_like_person("Verma Packaging Pvt Ltd", "Verma Packaging Pvt Ltd", "Anil Verma")
    # legal name without a suffix: only the signatory rule applies
    assert not looks_like_person("CONGOMET TRADING HOUSE", "CONGOMET TRADING HOUSE", "Rohan Kapoor")
    # one-token or 5-token holders are not person-shaped
    assert not looks_like_person("Verma", "Verma Packaging Pvt Ltd", "Anil Kumar")
    assert not looks_like_person("A B C D E", "Verma Packaging Pvt Ltd", None)


# Review fix: an account held in the company's own name is never "a person".
@pytest.mark.parametrize("holder,legal,signatory", [
    ("Rajesh Sharma Enterprises Pvt Ltd", "Rajesh Sharma Enterprises Pvt Ltd", "Rajesh Sharma"),
    ("Ravi Kumar & Sons", "Ravi Kumar & Sons", "Ravi Kumar"),
    ("Mehta Brothers", "Mehta Brothers Pvt Ltd", "Suresh Mehta"),
    ("SAHYADRI SPICES", "Sahyadri Spices Private Limited", "Vikram Deshpande"),
    ("Ravi Kumar", "Ravi Kumar & Co", "Ravi Kumar"),
    ("Ravi Kumar", "Ravi Kumar & Co", None),
])
def test_company_named_holder_is_not_a_person(holder, legal, signatory):
    assert not looks_like_person(holder, legal, signatory)


def test_e2b_holder_still_a_person():
    assert looks_like_person("Anil Kumar Verma", "Verma Packaging Pvt Ltd", "Anil Kumar Verma")
    assert looks_like_person("Anil Kumar Verma", "Verma Packaging Pvt Ltd", None)
