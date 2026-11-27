import pytest

from vte.checks.catalog import make_result
from vte.decision import decide
from vte.models import IssueCode, Stage


def _r(cid, code=None, severity=None):
    return make_result(cid, Stage.format, code, "s", "r", [], [],
                       vendor_text="fix it", severity=severity)


def _run(*results):
    return {r.check_id: r for r in results}


def test_all_ok_is_approved_with_zero_risk():
    d = decide(_run(_r("a"), _r("b")))
    assert d.status == "APPROVED"
    assert d.reasons == []
    assert d.risk_score == 0
    assert d.risk_breakdown == []


def test_staff_review_rule():
    d = decide(_run(_r("a"), _r("z", IssueCode.EDIT_METADATA), _r("y", IssueCode.VENDOR_NOTE)))
    assert d.status == "PENDING_STAFF"
    assert d.reasons == ["y", "z"]


def test_vendor_action_rule():
    d = decide(_run(_r("a", IssueCode.DOC_MISSING), _r("b")))
    assert d.status == "PENDING_VENDOR"
    assert d.reasons == ["a"]


def test_hard_fail_rule():
    d = decide(_run(_r("s", IssueCode.SANCTIONS_HIT)))
    assert d.status == "REJECTED"
    assert d.reasons == ["s"]


def test_vendor_action_beats_staff_review():
    d = decide(_run(_r("v", IssueCode.DOC_STALE), _r("s", IssueCode.EDIT_METADATA)))
    assert d.status == "PENDING_VENDOR"
    assert d.reasons == ["v"]


def test_hard_fail_beats_vendor_action():
    d = decide(_run(_r("h", IssueCode.GSTIN_CANCELLED), _r("v", IssueCode.DOC_STALE),
                    _r("s", IssueCode.EDIT_METADATA)))
    assert d.status == "REJECTED"
    assert d.reasons == ["h"]


def test_risk_score_capped_at_100():
    d = decide(_run(_r("h", IssueCode.GSTIN_CANCELLED), _r("v", IssueCode.DOC_STALE)))
    assert d.risk_score == 100


def test_risk_breakdown_sorted_and_includes_weighted_ok():
    d = decide(_run(
        _r("b", IssueCode.EDIT_METADATA),
        _r("a", IssueCode.VENDOR_NOTE),
        _r("g", None, severity=0.15),
        _r("v", IssueCode.DOC_STALE),
        _r("z"),
    ))
    assert d.risk_breakdown == [("v", 30.0), ("a", 20.0), ("b", 20.0), ("g", 15.0)]
    assert d.risk_score == 85
    assert d.status == "PENDING_VENDOR"


def test_empty_run_is_never_approved():
    with pytest.raises(ValueError, match="no checks"):
        decide({})
