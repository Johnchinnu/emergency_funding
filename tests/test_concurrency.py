"""REQ-06 / AC-13: competing approvals cannot overspend.

Each approval runs on its own SQLite connection, released at the same moment by a barrier.
The process test uses separate OS processes, so nothing is shared but the database file.
"""
from __future__ import annotations

import multiprocessing as mp
import threading
from pathlib import Path

import pytest

from bridge_mcp.errors import AppError
from bridge_mcp.service import Service

from conftest import assert_invariants

UTIL = "fund-bridge-util"  # $500.00


def _make_pending(svc: Service, n: int) -> list[str]:
    cw = svc.caller("stf-bridge-cw")
    return [svc.create_request(cw, "par-bridge-001", UTIL, "300.00", f"Bill {i}").request.id for i in range(n)]


@pytest.mark.parametrize("run", range(20))
def test_competing_approvals_threads(db_path, run):
    svc = Service(db_path)
    ids = _make_pending(svc, 5)
    barrier = threading.Barrier(len(ids))
    outcomes: list[str] = []
    lock = threading.Lock()

    def approve(request_id: str) -> None:
        local = Service(db_path)
        pm = local.caller("stf-bridge-pm")
        barrier.wait()
        try:
            local.approve_request(pm, request_id)
            result = "ok"
        except AppError as err:
            result = err.code
        with lock:
            outcomes.append(result)

    threads = [threading.Thread(target=approve, args=(i,)) for i in ids]
    for t in threads:
        t.start()
    for t in threads:
        t.join()

    assert sorted(outcomes) == ["INSUFFICIENT_FUNDS"] * 4 + ["ok"]
    assert svc.get_fund_summary(svc.caller("stf-bridge-pm"), UTIL).committed == "300.00"
    assert_invariants(db_path)


def _approve_in_process(args: tuple[str, str, object]) -> str:
    db_path, request_id, barrier = args
    svc = Service(Path(db_path))
    pm = svc.caller("stf-bridge-pm")
    barrier.wait()  # type: ignore[attr-defined]
    try:
        svc.approve_request(pm, request_id)
        return "ok"
    except AppError as err:
        return err.code


def test_competing_approvals_processes(db_path):
    svc = Service(db_path)
    ids = _make_pending(svc, 4)
    ctx = mp.get_context("spawn")
    with ctx.Manager() as manager:
        barrier = manager.Barrier(len(ids))
        with ctx.Pool(len(ids)) as pool:
            outcomes = pool.map(_approve_in_process, [(str(db_path), i, barrier) for i in ids])
    assert sorted(outcomes) == ["INSUFFICIENT_FUNDS"] * 3 + ["ok"]
    assert_invariants(db_path)


def test_competing_payment_retries(db_path):
    """Several finance retries of the same payment at once: exactly one takes effect (REQ-07)."""
    svc = Service(db_path)
    rid = _make_pending(svc, 1)[0]
    svc.approve_request(svc.caller("stf-bridge-pm"), rid)
    barrier = threading.Barrier(5)
    outcomes: list[str] = []

    def pay() -> None:
        local = Service(db_path)
        fin = local.caller("stf-bridge-fin")
        barrier.wait()
        try:
            local.record_payment(fin, rid)
            outcomes.append("ok")
        except AppError as err:
            outcomes.append(err.code)

    threads = [threading.Thread(target=pay) for _ in range(5)]
    for t in threads:
        t.start()
    for t in threads:
        t.join()
    assert sorted(outcomes) == ["INVALID_TRANSITION"] * 4 + ["ok"]
    f = svc.get_fund_summary(svc.caller("stf-bridge-fin"), UTIL)
    assert (f.paid, f.committed, f.available) == ("300.00", "0.00", "200.00")
    assert_invariants(db_path)
