from vte.checks.formats import (
    is_valid_eu_vat,
    is_valid_gstin,
    is_valid_ifsc,
    is_valid_iban,
    is_valid_indian_phone,
    is_valid_pan,
    is_valid_pincode,
    pan_from_gstin,
)


def test_gstin_known_valid():
    assert is_valid_gstin("27AAPFU0939F1ZV")
    assert not is_valid_gstin("27AAPFU0939F1ZW")
    assert is_valid_gstin("27aapfu0939f1zv ")


def test_pan_from_gstin():
    assert pan_from_gstin("27AAPFU0939F1ZV") == "AAPFU0939F"


def test_pan_ifsc_phone_pincode():
    assert is_valid_pan("ABCDE1234F") and not is_valid_pan("ABCD1234F")
    assert is_valid_ifsc("HDFC0001234") and not is_valid_ifsc("HDFC1001234")
    assert is_valid_indian_phone("+91 98765 43210") and not is_valid_indian_phone("5876543210")
    assert is_valid_pincode("560001") and not is_valid_pincode("060001")


def test_eu_vat():
    assert is_valid_eu_vat("DE123456789", "DE")
    assert not is_valid_eu_vat("FRXX123456789", "DE")
    assert is_valid_eu_vat("NL123456789B01", "NL")


def test_iban():
    assert is_valid_iban("DE89370400440532013000")
    assert not is_valid_iban("DE89370400440532013001")
    assert is_valid_iban("NL91ABNA0417164300")
