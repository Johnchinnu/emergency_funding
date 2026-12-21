"""REQ-01..04, REQ-07, REQ-12, REQ-16: transitions and funding math (AC-01..08, AC-14, AC-17, AC-18)."""
import sqlite3

import pytest

from bridge_mcp.reset import reset

from conftest import assert_invariants, expect_error, snapshot

RENT = "fund-bridge-rent"
UTIL = "fund-bridge-util"
P1 = "par-bridge-001"


def create(svc, cw, amount="300.00", fund=RENT, **kw):
    return svc.create_request(cw, P1, fund, amount, "Rent arrears", **kw).request


def test_happy_path_matches_brief_example(svc, db_path, cw, pm, fin):
    # AC-01: create reserves nothing
    req = create(svc, cw)
    assert req.status == "pending"
    f = svc.get_fund_summary(cw, RENT)
    assert (f.available, f.committed, f.paid) == ("10000.00", "0.00", "0.00")
    # AC-02: approve reserves full amount
    res = svc.approve_request(pm, req.id)
    assert res.request.status == "approved"
    assert (res.fund.available, res.fund.committed, res.fund.paid) == ("9700.00", "300.00", "0.00")
    # AC-03: pay moves committed -> paid, available unchanged
    res = svc.record_payment(fin, req.id)
    assert res.request.status == "paid"
    assert (res.fund.available, res.fund.committed, res.fund.paid) == ("9700.00", "0.00", "300.00")
    assert res.fund.available_cents == 970_000
    detail = svc.get_request(fin, req.id)
    assert [e.action for e in detail.history] == ["created", "approved", "paid"]
    assert detail.request.decided_by == "stf-bridge-pm" and detail.request.paid_by == "stf-bridge-fin"
    assert_invariants(db_path)


def test_pay_twice_has_no_second_effect(svc, db_path, cw, pm, fin):  # AC-04
    req = create(svc, cw)
    svc.approve_request(pm, req.id)
    svc.record_payment(fin, req.id)
    before = snapshot(db_path)
    err = expect_error("INVALID_TRANSITION", svc.record_payment, fin, req.id)
    assert err.details["current_status"] == "paid"
    assert snapshot(db_path) == before


def test_approve_twice_has_no_second_effect(svc, db_path, cw, pm):  # AC-05
    req = create(svc, cw)
    svc.approve_request(pm, req.id)
    before = snapshot(db_path)
    expect_error("INVALID_TRANSITION", svc.approve_request, pm, req.id)
    assert snapshot(db_path) == before
    assert svc.get_fund_summary(pm, RENT).committed == "300.00"


def test_insufficient_funds_leaves_request_pending(svc, db_path, cw, pm):  # AC-06
    first = create(svc, cw, fund=UTIL)
    second = create(svc, cw, fund=UTIL)
    svc.approve_request(pm, first.id)
    before = snapshot(db_path)
    err = expect_error("INSUFFICIENT_FUNDS", svc.approve_request, pm, second.id)
    assert err.details == {"available": "200.00", "requested": "300.00"}
    assert snapshot(db_path) == before
    assert svc.get_request(pm, second.id).request.status == "pending"


def test_exact_remaining_balance_can_be_approved(svc, db_path, cw, pm):
    a = create(svc, cw, amount="300.00", fund=UTIL)
    b = create(svc, cw, amount="200.00", fund=UTIL)
    svc.approve_request(pm, a.id)
    res = svc.approve_request(pm, b.id)
    assert res.fund.available == "0.00"
    expect_error("INSUFFICIENT_FUNDS", svc.approve_request, pm, create(svc, cw, amount="0.01", fund=UTIL).id)
    assert_invariants(db_path)


def test_paid_money_still_counts_against_fund(svc, db_path, cw, pm, fin):
    a = create(svc, cw, amount="400.00", fund=UTIL)
    svc.approve_request(pm, a.id)
    svc.record_payment(fin, a.id)
    b = create(svc, cw, amount="100.01", fund=UTIL)
    expect_error("INSUFFICIENT_FUNDS", svc.approve_request, pm, b.id)


def test_reject_then_approve(svc, db_path, cw, pm):  # AC-07
    req = create(svc, cw)
    res = svc.reject_request(pm, req.id, reason="Duplicate of another request")
    assert res.request.status == "rejected"
    assert res.request.decision_note == "Duplicate of another request"
    assert svc.get_fund_summary(pm, RENT).available == "10000.00"
    expect_error("INVALID_TRANSITION", svc.approve_request, pm, req.id)
    expect_error("INVALID_TRANSITION", svc.reject_request, pm, req.id)


def test_cannot_pay_pending_or_rejected(svc, cw, pm, fin):  # AC-08
    req = create(svc, cw)
    expect_error("INVALID_TRANSITION", svc.record_payment, fin, req.id)
    svc.reject_request(pm, req.id)
    expect_error("INVALID_TRANSITION", svc.record_payment, fin, req.id)


def test_cannot_reject_approved_or_paid(svc, cw, pm, fin):
    req = create(svc, cw)
    svc.approve_request(pm, req.id)
    expect_error("INVALID_TRANSITION", svc.reject_request, pm, req.id)
    svc.record_payment(fin, req.id)
    expect_error("INVALID_TRANSITION", svc.reject_request, pm, req.id)


def test_idempotent_create(svc, db_path, cw):  # AC-14
    first = svc.create_request(cw, P1, RENT, "300.00", "Rent", idempotency_key="k1")
    again = svc.create_request(cw, P1, RENT, "300", "Rent", idempotency_key="k1")
    assert not first.replayed and again.replayed
    assert again.request.id == first.request.id
    assert len(svc.list_requests(cw).requests) == 1
    before = snapshot(db_path)
    expect_error("IDEMPOTENCY_CONFLICT", svc.create_request, cw, P1, RENT, "301.00", "Rent", idempotency_key="k1")
    assert snapshot(db_path) == before


def test_without_key_creates_separate_requests(svc, cw):
    create(svc, cw)
    create(svc, cw)
    assert len(svc.list_requests(cw).requests) == 2


def test_list_filters(svc, cw, pm):
    a = create(svc, cw)
    create(svc, cw, fund=UTIL)
    svc.approve_request(pm, a.id)
    assert [r.id for r in svc.list_requests(cw, status="approved").requests] == [a.id]
    assert len(svc.list_requests(cw, fund_id=UTIL).requests) == 1
    assert len(svc.list_requests(cw, limit=1).requests) == 1
    expect_error("VALIDATION_ERROR", svc.list_requests, cw, status="done")
    expect_error("VALIDATION_ERROR", svc.list_requests, cw, limit=0)
    expect_error("VALIDATION_ERROR", svc.list_requests, cw, limit=101)


def test_request_content_is_immutable_in_storage(svc, db_path, cw):  # AC-17 / REQ-16
    req = create(svc, cw)
    conn = sqlite3.connect(db_path)
    try:
        with pytest.raises(sqlite3.IntegrityError, match="immutable"):
            conn.execute("UPDATE requests SET amount_cents = 1 WHERE id = ?", (req.id,))
    finally:
        conn.close()


def test_db_rejects_overspend_even_if_code_is_bypassed(db_path):
    conn = sqlite3.connect(db_path)
    try:
        with pytest.raises(sqlite3.IntegrityError):
            conn.execute("UPDATE funds SET committed_cents = allocation_cents + 1 WHERE id = ?", (UTIL,))
    finally:
        conn.close()


def test_reset_is_repeatable(svc, db_path, cw):  # AC-18
    create(svc, cw)
    reset(db_path)
    first = snapshot(db_path)
    reset(db_path)
    assert snapshot(db_path) == first
    assert first["requests"] == [] and len(first["funds"]) == 3
