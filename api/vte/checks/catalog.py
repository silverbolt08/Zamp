"""Issue-code -> outcome/severity tables and the single factory for CheckResult."""

from vte.models import STATUS_OF_OUTCOME, CheckResult, Evidence, IssueCode, Outcome, Stage

_BY_OUTCOME = {
    Outcome.hard_fail: (
        "GSTIN_CANCELLED GSTIN_SUSPENDED REGISTRY_GSTIN_MISMATCH SANCTIONS_HIT "
        "SHARED_BANK_WITH_REJECTED SHARED_PAN_WITH_REJECTED"
    ),
    Outcome.vendor_action: (
        "DOC_MISSING DOC_STALE DOC_UNREADABLE FIELD_INVALID FIELD_MISMATCH "
        "BANK_ACCOUNT_NOT_IN_COMPANY_NAME NAME_MISMATCH"
    ),
    Outcome.staff_review: (
        "LOW_CONFIDENCE GSTIN_NOT_IN_REGISTRY REGISTRY_NAME_PARTIAL NAME_PARTIAL_MATCH "
        "EDIT_METADATA SANCTIONS_POSSIBLE GRAPH_LINK_REVIEW VENDOR_NOTE"
    ),
}
OUTCOME_OF: dict[IssueCode, Outcome] = {
    IssueCode[name]: outcome for outcome, names in _BY_OUTCOME.items() for name in names.split()
}

SEVERITY: dict[Outcome, float] = {
    Outcome.ok: 0.0,
    Outcome.vendor_action: 0.3,
    Outcome.staff_review: 0.2,
    Outcome.hard_fail: 1.0,
}
SEVERITY_OF_CODE: dict[IssueCode, float] = {IssueCode.LOW_CONFIDENCE: 0.1}

__all__ = ["OUTCOME_OF", "SEVERITY", "SEVERITY_OF_CODE", "IssueCode", "make_result"]


def make_result(
    check_id: str,
    stage: Stage,
    issue_code: IssueCode | None,
    summary: str,
    rule_text: str,
    evidence: list[Evidence],
    depends_on: list[str],
    vendor_text: str | None = None,
    severity: float | None = None,
) -> CheckResult:
    outcome = OUTCOME_OF[issue_code] if issue_code is not None else Outcome.ok
    if outcome is Outcome.vendor_action:
        if not (vendor_text and vendor_text.strip()):
            raise ValueError(f"{check_id}: vendor_text required for vendor_action ({issue_code})")
    else:
        vendor_text = None
    if severity is None:
        severity = SEVERITY_OF_CODE.get(issue_code, SEVERITY[outcome]) if issue_code else 0.0
    return CheckResult(
        check_id=check_id,
        stage=stage,
        outcome=outcome,
        status=STATUS_OF_OUTCOME[outcome],
        issue_code=issue_code,
        severity=severity,
        summary=summary,
        vendor_text=vendor_text,
        rule_text=rule_text,
        evidence=evidence,
        depends_on=depends_on,
    )
