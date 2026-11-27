import pytest

from vte.checks.catalog import OUTCOME_OF, IssueCode, make_result
from vte.models import CheckResult, Outcome, Stage


def mk(code, **kw):
    return make_result("c.x", Stage.format, code, "s", "r", [], [], **kw)


@pytest.mark.parametrize(
    "code,outcome,status,sev,kw",
    [
        (IssueCode.REGISTRY_GSTIN_MISMATCH, "hard_fail", "fail", 1.0, {}),
        (IssueCode.DOC_MISSING, "vendor_action", "fail", 0.3, {"vendor_text": "Please upload."}),
        (IssueCode.EDIT_METADATA, "staff_review", "warn", 0.2, {}),
        (IssueCode.LOW_CONFIDENCE, "staff_review", "warn", 0.1, {}),
        (None, "ok", "pass", 0.0, {}),
    ],
)
def test_make_result_derives_outcome(code, outcome, status, sev, kw):
    r = mk(code, **kw)
    assert (r.outcome.value, r.status, r.severity) == (outcome, status, sev)
    assert r.model_dump()["status"] == status


def test_every_code_has_outcome():
    assert set(OUTCOME_OF) == set(IssueCode)


def test_vendor_action_requires_vendor_text_and_others_drop_it():
    with pytest.raises(ValueError):
        mk(IssueCode.DOC_MISSING)
    assert mk(IssueCode.EDIT_METADATA, vendor_text="x").vendor_text is None


def test_explicit_severity_wins():
    assert mk(IssueCode.EDIT_METADATA, severity=0.5).severity == 0.5


def test_inconsistent_status_rejected():
    with pytest.raises(ValueError):
        CheckResult(
            check_id="a", stage=Stage.format, outcome=Outcome.ok, status="fail",
            issue_code=None, severity=0, summary="", vendor_text=None, rule_text="",
            evidence=[], depends_on=[],
        )  # fmt: skip
