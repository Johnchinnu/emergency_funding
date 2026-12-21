"""MCP server (stdio). Thin wrappers over Service; no business logic here.

Identity comes only from the BRIDGE_STAFF_ID environment variable set by the launcher (REQ-08, REQ-15).
Check order per spec §4: identity -> role -> arguments -> tenant lookup -> state/funds.
Logs go to stderr (and optionally a file), never stdout, which carries the MCP protocol (REQ-14).
"""
from __future__ import annotations

import json
import logging
import os
import sys
from collections.abc import Callable
from pathlib import Path
from typing import Any, TypeVar

from mcp.server.mcpserver import MCPServer
from mcp.server.mcpserver.exceptions import ToolError, UnexpectedToolError
from mcp_types import CallToolResult, TextContent, ToolAnnotations
from pydantic import ValidationError

from . import db
from .errors import INTERNAL, VALIDATION_ERROR, AppError
from .models import (
    CallerOut,
    CreateRequestResult,
    DecisionResult,
    FundEffectResult,
    FundList,
    FundSummary,
    ParticipantList,
    RequestDetail,
    RequestList,
)
from .permissions import TOOL_ROLES, Caller, authorize
from .service import Service

log = logging.getLogger("bridge_mcp")
T = TypeVar("T")

READ_ONLY = ToolAnnotations(readOnlyHint=True, destructiveHint=False, idempotentHint=True, openWorldHint=False)
WRITE = ToolAnnotations(readOnlyHint=False, destructiveHint=False, idempotentHint=False, openWorldHint=False)


def error_result(err: AppError) -> CallToolResult:
    payload = err.to_dict()
    return CallToolResult(
        content=[TextContent(type="text", text=json.dumps(payload))],
        structured_content=payload,
        is_error=True,
    )


class BridgeServer(MCPServer):
    """MCPServer that authenticates and authorises every call before arguments are parsed."""

    def __init__(self, service: Service, staff_id: str | None):
        super().__init__(
            name="community-bridge-funding",
            instructions=(
                "Emergency assistance funding for Community Bridge staff. The caller's identity and role are "
                "fixed by the server configuration; call whoami to see them. Amounts are USD decimal strings."
            ),
            log_level="WARNING",
        )
        self.service = service
        self.staff_id = staff_id

    def current_caller(self) -> Caller:
        return self.service.caller(self.staff_id)

    async def call_tool(self, name: str, arguments: dict[str, Any], context: Any = None) -> Any:
        tool = self._tool_manager.get_tool(name)
        if tool is not None and name in TOOL_ROLES:
            try:
                caller = self.current_caller()          # identity (UNAUTHENTICATED)
                authorize(caller, name)                 # role (FORBIDDEN)
                allowed = set(tool.parameters.get("properties", {}))
                unknown = sorted(set(arguments or {}) - allowed)
                if unknown:
                    raise AppError(VALIDATION_ERROR, "unknown arguments", {"fields": unknown})
            except AppError as err:
                log.info("tool %s refused: %s", name, err.code)
                return error_result(err)
        try:
            return await super().call_tool(name, arguments, context)
        except ToolError as exc:
            if isinstance(exc.__cause__, ValidationError) and not isinstance(exc, UnexpectedToolError):
                fields = sorted({".".join(str(p) for p in e["loc"]) for e in exc.__cause__.errors()})
                return error_result(AppError(VALIDATION_ERROR, "invalid arguments", {"fields": fields}))
            raise


def _run(fn: Callable[[], T]) -> T | CallToolResult:
    try:
        return fn()
    except AppError as err:
        log.info("tool error %s: %s", err.code, err.message)
        return error_result(err)
    except Exception:  # never leak internals to the client
        log.exception("unexpected error")
        return error_result(AppError(INTERNAL, "internal error; nothing was changed"))


def build_server(db_path: Path, staff_id: str | None) -> BridgeServer:
    service = Service(db_path)
    server = BridgeServer(service, staff_id)

    def caller() -> Caller:
        return server.current_caller()

    @server.tool(annotations=READ_ONLY)
    def whoami() -> CallerOut:
        """Return the configured staff member: id, name, role and nonprofit. All roles."""
        return _run(lambda: service.whoami(caller()))  # type: ignore[return-value]

    @server.tool(annotations=READ_ONLY)
    def list_participants(name_contains: str | None = None) -> ParticipantList:
        """List participants in your nonprofit, optionally filtered by part of their name. All roles."""
        return _run(lambda: service.list_participants(caller(), name_contains))  # type: ignore[return-value]

    @server.tool(annotations=READ_ONLY)
    def list_funds() -> FundList:
        """List your nonprofit's funds with allocation, committed, paid and available amounts. All roles."""
        return _run(lambda: service.list_funds(caller()))  # type: ignore[return-value]

    @server.tool(annotations=READ_ONLY)
    def get_fund_summary(fund_id: str) -> FundSummary:
        """Funding summary for one fund: available = allocation - committed - paid. All roles."""
        return _run(lambda: service.get_fund_summary(caller(), fund_id))  # type: ignore[return-value]

    @server.tool(annotations=WRITE)
    def create_request(
        participant_id: str,
        fund_id: str,
        amount: str,
        purpose: str,
        idempotency_key: str | None = None,
    ) -> CreateRequestResult:
        """Submit a pending assistance request. Case workers only. Reserves no money.

        amount is a USD decimal string such as "300.00". Pass the same idempotency_key when retrying
        so a retry returns the original request instead of creating a duplicate.
        """
        return _run(  # type: ignore[return-value]
            lambda: service.create_request(caller(), participant_id, fund_id, amount, purpose, idempotency_key)
        )

    @server.tool(annotations=READ_ONLY)
    def get_request(request_id: str) -> RequestDetail:
        """Get one request with its status history. All roles."""
        return _run(lambda: service.get_request(caller(), request_id))  # type: ignore[return-value]

    @server.tool(annotations=READ_ONLY)
    def list_requests(
        status: str | None = None,
        fund_id: str | None = None,
        participant_id: str | None = None,
        limit: int | None = None,
    ) -> RequestList:
        """List requests, newest first. Filter by status (pending, approved, rejected, paid), fund or participant.
        limit 1-100, default 50. All roles."""
        return _run(  # type: ignore[return-value]
            lambda: service.list_requests(caller(), status, fund_id, participant_id, limit)
        )

    @server.tool(annotations=WRITE)
    def approve_request(request_id: str, note: str | None = None) -> FundEffectResult:
        """Approve a pending request and reserve its full amount from the fund. Program managers only.
        Fails with INSUFFICIENT_FUNDS if the fund cannot cover it, leaving it pending."""
        return _run(lambda: service.approve_request(caller(), request_id, note))  # type: ignore[return-value]

    @server.tool(annotations=WRITE)
    def reject_request(request_id: str, reason: str | None = None) -> DecisionResult:
        """Reject a pending request. Program managers only. Funding is unchanged."""
        return _run(lambda: service.reject_request(caller(), request_id, reason))  # type: ignore[return-value]

    @server.tool(annotations=WRITE)
    def record_payment(request_id: str, note: str | None = None) -> FundEffectResult:
        """Record the simulated full payment of an approved request. Finance staff only.
        Moves the amount from committed to paid; available is unchanged. Succeeds once per request."""
        return _run(lambda: service.record_payment(caller(), request_id, note))  # type: ignore[return-value]

    return server


def configure_logging() -> None:
    handlers: list[logging.Handler] = [logging.StreamHandler(sys.stderr)]
    log_file = os.environ.get("BRIDGE_LOG_FILE")
    if log_file:
        handlers.append(logging.FileHandler(log_file, encoding="utf-8"))
    logging.basicConfig(
        level=os.environ.get("BRIDGE_LOG_LEVEL", "INFO"),
        format="%(asctime)s %(levelname)s %(name)s %(message)s",
        handlers=handlers,
        force=True,
    )


def main() -> None:
    configure_logging()
    db_path = db.default_db_path()
    staff_id = os.environ.get("BRIDGE_STAFF_ID")
    if not db_path.exists():
        log.error("database %s not found; run: python -m bridge_mcp.reset", db_path)
    elif not staff_id:
        log.error("BRIDGE_STAFF_ID is not set; every tool will return UNAUTHENTICATED")
    log.info("starting stdio server (db=%s, staff=%s)", db_path, staff_id or "<none>")
    build_server(db_path, staff_id).run("stdio")


if __name__ == "__main__":
    main()
