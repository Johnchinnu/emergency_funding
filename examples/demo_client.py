"""Reproducible MCP client demo: discover tools, create, approve, pay, final funding summary.

Each step connects as the fixture identity allowed to do it, by launching the server over stdio with
BRIDGE_STAFF_ID set, just as an MCP client config would. No language model is involved.

    python -m bridge_mcp.reset
    python examples/demo_client.py
"""
from __future__ import annotations

import asyncio
import json
import os
import sys

from mcp import Client, StdioServerParameters


def server(staff_id: str) -> StdioServerParameters:
    env = {"BRIDGE_STAFF_ID": staff_id, "BRIDGE_LOG_LEVEL": "WARNING"}
    if os.environ.get("BRIDGE_DB_PATH"):
        env["BRIDGE_DB_PATH"] = os.environ["BRIDGE_DB_PATH"]
    return StdioServerParameters(command=sys.executable, args=["-m", "bridge_mcp.server"], env=env)


def show(title: str, result) -> dict:
    data = result.structured_content
    print(f"\n== {title}{'  [ERROR]' if result.is_error else ''}")
    print(json.dumps(data, indent=2))
    if result.is_error:
        raise SystemExit(f"demo stopped: {data['error']['code']} (did you run python -m bridge_mcp.reset?)")
    return data


async def main() -> None:
    fund = "fund-bridge-rent"

    async with Client(server("stf-bridge-cw")) as cw:
        tools = await cw.list_tools()
        print("== 1. Discovered tools")
        for t in tools.tools:
            print(f"  - {t.name}: {(t.description or '').splitlines()[0]}")
        show("2. whoami (case worker)", await cw.call_tool("whoami", {}))
        show("3. Fund before", await cw.call_tool("get_fund_summary", {"fund_id": fund}))
        created = show("4. Case worker creates a $300.00 request", await cw.call_tool("create_request", {
            "participant_id": "par-bridge-001", "fund_id": fund, "amount": "300.00",
            "purpose": "Past-due rent for December",
        }))
        request_id = created["request"]["id"]

    async with Client(server("stf-bridge-pm")) as pm:
        show("5. Program manager approves (reserves funds)", await pm.call_tool(
            "approve_request", {"request_id": request_id, "note": "Verified lease and arrears notice"}))

    async with Client(server("stf-bridge-fin")) as fin:
        show("6. Finance records the simulated payment", await fin.call_tool(
            "record_payment", {"request_id": request_id, "note": "Simulated check #1001"}))
        retry = await fin.call_tool("record_payment", {"request_id": request_id})
        print(f"\n== 7. Payment retry is refused: {retry.structured_content['error']['code']}")
        show("8. Final funding summary", await fin.call_tool("get_fund_summary", {"fund_id": fund}))


if __name__ == "__main__":
    asyncio.run(main())
