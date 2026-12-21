"""Manual check: the server rejects a missing or unknown staff identity (REQ-08).

    python examples/check_identity.py
Expected: both lines end in UNAUTHENTICATED.
"""
from __future__ import annotations

import asyncio
import os
import sys

from mcp import Client, StdioServerParameters


async def check(staff_id: str | None) -> None:
    env = {"BRIDGE_LOG_LEVEL": "ERROR"}
    if os.environ.get("BRIDGE_DB_PATH"):
        env["BRIDGE_DB_PATH"] = os.environ["BRIDGE_DB_PATH"]
    if staff_id is not None:
        env["BRIDGE_STAFF_ID"] = staff_id
    params = StdioServerParameters(command=sys.executable, args=["-m", "bridge_mcp.server"], env=env)
    async with Client(params) as client:
        result = await client.call_tool("whoami", {})
        code = result.structured_content["error"]["code"] if result.is_error else "OK (unexpected!)"
        print(f"BRIDGE_STAFF_ID={staff_id!r:14} -> {code}")


async def main() -> None:
    await check(None)
    await check("stf-nobody")


if __name__ == "__main__":
    asyncio.run(main())
