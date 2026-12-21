"""REQ-08, REQ-09, REQ-10, REQ-12: identity, roles, nonprofit boundary (AC-09, AC-10, AC-11)."""
import pytest

from conftest import expect_error, snapshot

RENT = "fund-bridge-rent"
P1 = "par-bridge-001"


@pytest.mark.parametrize("staff_id", [None, "", "  ", "stf-nobody", "STF-BRIDGE-PM"])
def test_missing_or_unknown_identity(svc, staff_id):  # AC-11
    expect_error("UNAUTHENTICATED", svc.caller, staff_id)


def test_role_matrix(svc, db_path, cw, pm, fin):  # AC-09
    req = svc.create_request(cw, P1, RENT, "300.00", "Rent").request
    before = snapshot(db_path)
    expect_error("FORBIDDEN", svc.create_request, pm, P1, RENT, "1.00", "x")
    expect_error("FORBIDDEN", svc.create_request, fin, P1, RENT, "1.00", "x")
    expect_error("FORBIDDEN", svc.approve_request, cw, req.id)
    expect_error("FORBIDDEN", svc.approve_request, fin, req.id)
    expect_error("FORBIDDEN", svc.reject_request, cw, req.id)
    expect_error("FORBIDDEN", svc.reject_request, fin, req.id)
    expect_error("FORBIDDEN", svc.record_payment, cw, req.id)
    expect_error("FORBIDDEN", svc.record_payment, pm, req.id)
    assert snapshot(db_path) == before


def test_all_roles_can_read(svc, cw, pm, fin):
    req = svc.create_request(cw, P1, RENT, "300.00", "Rent").request
    for who in (cw, pm, fin):
        assert svc.whoami(who).nonprofit_id == "np-bridge"
        assert len(svc.list_funds(who).funds) == 2
        assert len(svc.list_participants(who).participants) == 3
        assert svc.get_request(who, req.id).request.id == req.id
        assert svc.get_fund_summary(who, RENT).fund_id == RENT


def test_cross_nonprofit_is_invisible(svc, db_path, cw, pm, harbor_cw, harbor_pm):  # AC-10
    req = svc.create_request(cw, P1, RENT, "300.00", "Rent").request
    before = snapshot(db_path)
    expect_error("NOT_FOUND", svc.get_request, harbor_cw, req.id)
    expect_error("NOT_FOUND", svc.approve_request, harbor_pm, req.id)
    expect_error("NOT_FOUND", svc.reject_request, harbor_pm, req.id)
    expect_error("NOT_FOUND", svc.record_payment, svc.caller("stf-harbor-fin"), req.id)
    expect_error("NOT_FOUND", svc.get_fund_summary, harbor_cw, RENT)
    expect_error("NOT_FOUND", svc.create_request, harbor_cw, P1, "fund-harbor-general", "1.00", "x")
    expect_error("NOT_FOUND", svc.create_request, harbor_cw, "par-harbor-001", RENT, "1.00", "x")
    assert snapshot(db_path) == before
    assert svc.list_requests(harbor_cw).requests == []
    assert [f.fund_id for f in svc.list_funds(harbor_cw).funds] == ["fund-harbor-general"]
    assert {p.id for p in svc.list_participants(harbor_cw).participants} == {"par-harbor-001", "par-harbor-002"}


def test_name_filter_is_tenant_scoped_and_literal(svc, cw, harbor_cw):
    assert [p.id for p in svc.list_participants(cw, "rivera").participants] == ["par-bridge-001"]
    assert svc.list_participants(harbor_cw, "rivera").participants == []
    assert svc.list_participants(cw, "%").participants == []
