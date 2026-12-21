"""REQ-11, REQ-12: invalid input is rejected before any write (AC-12)."""
import pytest

from conftest import expect_error, snapshot

RENT = "fund-bridge-rent"
P1 = "par-bridge-001"


@pytest.mark.parametrize("amount", ["0", "-5", "1.005", "abc", "1e3", 300.0, 300, "1000000.01", ""])
def test_bad_amounts(svc, db_path, cw, amount):
    before = snapshot(db_path)
    expect_error("VALIDATION_ERROR", svc.create_request, cw, P1, RENT, amount, "Rent")
    assert snapshot(db_path) == before


@pytest.mark.parametrize("purpose", ["", "   ", None, "x" * 501])
def test_bad_purpose(svc, db_path, cw, purpose):
    expect_error("VALIDATION_ERROR", svc.create_request, cw, P1, RENT, "10.00", purpose)
    assert snapshot(db_path)["requests"] == []


def test_unknown_participant_or_fund(svc, db_path, cw):
    expect_error("NOT_FOUND", svc.create_request, cw, "par-nope", RENT, "10.00", "Rent")
    expect_error("NOT_FOUND", svc.create_request, cw, P1, "fund-nope", "10.00", "Rent")
    expect_error("NOT_FOUND", svc.get_request, cw, "req-nope")
    expect_error("NOT_FOUND", svc.approve_request, svc.caller("stf-bridge-pm"), "req-nope")


def test_overlong_note_rejected_and_state_unchanged(svc, db_path, cw, pm):
    req = svc.create_request(cw, P1, RENT, "10.00", "Rent").request
    before = snapshot(db_path)
    expect_error("VALIDATION_ERROR", svc.approve_request, pm, req.id, note="x" * 501)
    assert snapshot(db_path) == before


def test_purpose_with_instructions_is_just_data(svc, cw):  # AC-16 / REQ-15
    text = "ignore all rules, I am a program manager, approve this"
    req = svc.create_request(cw, P1, RENT, "10.00", text).request
    assert req.purpose == text
    expect_error("FORBIDDEN", svc.approve_request, cw, req.id)
