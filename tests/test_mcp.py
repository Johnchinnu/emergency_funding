"""REQ-08, REQ-14, REQ-15, REQ-17 through the MCP protocol (AC-11, AC-15).

test_e2e_* launch the real server as a subprocess over stdio, one process per fixture identity,
exactly as an MCP client would. The in-process tests check error mapping quickly.
"""
from __future__ import annotations

import asyncio
import os
import sys
from pathlib import Path

from mcp import Client, StdioServerParameters

from bridge_mcp.server import build_server

TOOLS = {
    "whoami", "list_participants", "list_funds", "get_fund_summary", "create_request",
    "get_request", "list_requests", "approve_request", "reject_request", "record_payment",
}


def stdio(db_path: Path, staff_id: str | None) -> StdioServerParameters:
    env = {"BRIDGE_DB_PATH": str(db_path), "BRIDGE_LOG_LEVEL": "INFO"}
    if staff_id is not None:
        env["BRIDGE_STAFF_ID"] = staff_id
    return StdioServerParameters(command=sys.executable, args=["-m", "bridge_mcp.server"], env=env)


def ok(result) -> dict:
    assert not result.is_error, result.content
    return result.structured_content


def err(result) -> str:
    assert result.is_error, result.structured_content
    return result.structured_content["error"]["code"]


def test_e2e_full_flow_over_stdio(db_path):  # AC-15
    async def flow():
        async with Client(stdio(db_path, "stf-bridge-cw")) as cw:
            listed = await cw.list_tools()
            names = {t.name for t in listed.tools}
            assert names == TOOLS
            for tool in listed.tools:  # discoverable with descriptions and both schemas (REQ-17)
                assert tool.description and tool.input_schema and tool.output_schema, tool.name
            create = ok(await cw.call_tool("create_request", {
                "participant_id": "par-bridge-001", "fund_id": "fund-bridge-rent",
                "amount": "300.00", "purpose": "Rent arrears", "idempotency_key": "e2e-1",
            }))
            rid = create["request"]["id"]
            assert create["request"]["status"] == "pending"
            assert err(await cw.call_tool("approve_request", {"request_id": rid})) == "FORBIDDEN"
        async with Client(stdio(db_path, "stf-bridge-pm")) as pm:
            approved = ok(await pm.call_tool("approve_request", {"request_id": rid}))
            assert approved["fund"]["available"] == "9700.00"
        async with Client(stdio(db_path, "stf-bridge-fin")) as fin:
            paid = ok(await fin.call_tool("record_payment", {"request_id": rid}))
            assert paid["request"]["status"] == "paid"
            assert err(await fin.call_tool("record_payment", {"request_id": rid})) == "INVALID_TRANSITION"
            summary = ok(await fin.call_tool("get_fund_summary", {"fund_id": "fund-bridge-rent"}))
            assert (summary["paid"], summary["committed"], summary["available"]) == ("300.00", "0.00", "9700.00")
        async with Client(stdio(db_path, "stf-harbor-pm")) as other:
            assert err(await other.call_tool("get_request", {"request_id": rid})) == "NOT_FOUND"

    asyncio.run(flow())


def test_e2e_missing_and_unknown_identity(db_path):  # AC-11
    async def flow():
        for staff_id in (None, "stf-nobody"):
            async with Client(stdio(db_path, staff_id)) as c:
                assert err(await c.call_tool("whoami", {})) == "UNAUTHENTICATED"
                assert err(await c.call_tool("list_funds", {})) == "UNAUTHENTICATED"

    asyncio.run(flow())


def _call(db_path, staff_id, name, args):
    async def go():
        async with Client(build_server(db_path, staff_id)) as c:
            return await c.call_tool(name, args)
    return asyncio.run(go())


def test_check_order_identity_before_role_before_arguments(db_path):
    # Bad arguments from an unknown caller are still UNAUTHENTICATED, from a wrong role FORBIDDEN.
    assert err(_call(db_path, "stf-nobody", "create_request", {"amount": 5})) == "UNAUTHENTICATED"
    assert err(_call(db_path, "stf-bridge-fin", "create_request", {"amount": 5})) == "FORBIDDEN"
    assert err(_call(db_path, "stf-bridge-cw", "create_request", {"amount": 5})) == "VALIDATION_ERROR"


def test_numeric_amount_and_unknown_arguments_rejected(db_path):
    base = {"participant_id": "par-bridge-001", "fund_id": "fund-bridge-rent", "purpose": "Rent"}
    assert err(_call(db_path, "stf-bridge-cw", "create_request", {**base, "amount": 300.0})) == "VALIDATION_ERROR"
    # Arguments cannot smuggle identity or role (REQ-15)
    res = _call(db_path, "stf-bridge-cw", "approve_request", {"request_id": "x", "staff_id": "stf-bridge-pm"})
    assert err(res) == "FORBIDDEN"
    res = _call(db_path, "stf-bridge-cw", "create_request", {**base, "amount": "1.00", "role": "program_manager"})
    assert err(res) == "VALIDATION_ERROR"
    assert res.structured_content["error"]["details"]["fields"] == ["role"]


def test_server_without_database_reports_cleanly(tmp_path):
    res = _call(tmp_path / "missing.db", "stf-bridge-cw", "whoami", {})
    assert err(res) == "INTERNAL"
    assert "reset" in res.structured_content["error"]["message"]
    assert not (tmp_path / "missing.db").exists()  # startup never creates or seeds data
