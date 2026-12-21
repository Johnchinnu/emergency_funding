from __future__ import annotations

import sqlite3
from pathlib import Path

import pytest

from bridge_mcp.errors import AppError
from bridge_mcp.reset import reset
from bridge_mcp.service import Service


@pytest.fixture
def db_path(tmp_path: Path) -> Path:
    path = tmp_path / "bridge.db"
    reset(path)
    return path


@pytest.fixture
def svc(db_path: Path) -> Service:
    return Service(db_path)


@pytest.fixture
def cw(svc):
    return svc.caller("stf-bridge-cw")


@pytest.fixture
def pm(svc):
    return svc.caller("stf-bridge-pm")


@pytest.fixture
def fin(svc):
    return svc.caller("stf-bridge-fin")


@pytest.fixture
def harbor_cw(svc):
    return svc.caller("stf-harbor-cw")


@pytest.fixture
def harbor_pm(svc):
    return svc.caller("stf-harbor-pm")


def expect_error(code: str, fn, *args, **kwargs) -> AppError:
    with pytest.raises(AppError) as info:
        fn(*args, **kwargs)
    assert info.value.code == code, f"expected {code}, got {info.value.code}: {info.value.message}"
    return info.value


def snapshot(db_path: Path) -> dict:
    """Whole business state, to prove failed actions change nothing (REQ-12)."""
    conn = sqlite3.connect(db_path)
    try:
        return {
            t: conn.execute(f"SELECT * FROM {t} ORDER BY 1").fetchall()
            for t in ("funds", "requests", "audit_events")
        }
    finally:
        conn.close()


def assert_invariants(db_path: Path) -> None:
    """committed = sum(approved), paid = sum(paid), committed + paid <= allocation, per fund."""
    conn = sqlite3.connect(db_path)
    try:
        for fund_id, alloc, committed, paid in conn.execute(
            "SELECT id, allocation_cents, committed_cents, paid_cents FROM funds"
        ):
            approved_sum = conn.execute(
                "SELECT COALESCE(SUM(amount_cents),0) FROM requests WHERE fund_id=? AND status='approved'", (fund_id,)
            ).fetchone()[0]
            paid_sum = conn.execute(
                "SELECT COALESCE(SUM(amount_cents),0) FROM requests WHERE fund_id=? AND status='paid'", (fund_id,)
            ).fetchone()[0]
            assert committed == approved_sum, fund_id
            assert paid == paid_sum, fund_id
            assert 0 <= committed + paid <= alloc, fund_id
    finally:
        conn.close()
