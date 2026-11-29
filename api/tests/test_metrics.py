from eval.metrics import EvalRow, compute


def _row(i, exp, got, ec=(), gc=(), s=1.0):
    return EvalRow(id=i, expected=exp, got=got, expected_codes=list(ec), got_codes=list(gc),
                   seconds=s)


def test_hand_built_case():
    rows = [
        _row("a", "APPROVED", "APPROVED", s=2),
        _row("b", "APPROVED", "REJECTED", gc=["SANCTIONS_HIT"], s=4),      # false rejection
        _row("c", "REJECTED", "REJECTED", ["SANCTIONS_HIT"], ["SANCTIONS_HIT"], s=6),
        _row("d", "PENDING_STAFF", "PENDING_STAFF", ["EDIT_METADATA"], [], s=8),
    ]
    m = compute(rows)
    assert m.total == 4 and m.accuracy == 0.75
    assert m.false_rejection_rate == round(1 / 3, 4)   # 1 of 3 not-REJECTED got REJECTED
    assert m.false_approval_rate == 0.0                # 0 of 2 not-APPROVED got APPROVED
    assert m.avg_seconds == 5.0
    hit = m.per_code["SANCTIONS_HIT"]
    assert (hit.precision, hit.recall, hit.support, hit.raised) == (0.5, 1.0, 1, 2)
    meta = m.per_code["EDIT_METADATA"]
    assert (meta.precision, meta.recall, meta.support) == (None, 0.0, 1)
    assert m.confusion == {"APPROVED": {"APPROVED": 1, "REJECTED": 1},
                           "REJECTED": {"REJECTED": 1}, "PENDING_STAFF": {"PENDING_STAFF": 1}}


def test_false_rejection_example_from_plan():
    rows = [_row("a", "APPROVED", "REJECTED"), _row("b", "PENDING_VENDOR", "PENDING_VENDOR")]
    assert compute(rows).false_rejection_rate == 0.5


def test_empty():
    m = compute([])
    assert m.accuracy == 0.0 and m.false_rejection_rate is None
