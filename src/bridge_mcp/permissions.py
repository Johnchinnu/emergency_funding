"""Caller identity and role permissions (spec §5, REQ-08, REQ-09)."""
from __future__ import annotations

import sqlite3
from dataclasses import dataclass

from .errors import FORBIDDEN, UNAUTHENTICATED, AppError

ALL_ROLES = frozenset({"case_worker", "program_manager", "finance"})

TOOL_ROLES: dict[str, frozenset[str]] = {
    "whoami": ALL_ROLES,
    "list_participants": ALL_ROLES,
    "list_funds": ALL_ROLES,
    "get_fund_summary": ALL_ROLES,
    "get_request": ALL_ROLES,
    "list_requests": ALL_ROLES,
    "create_request": frozenset({"case_worker"}),
    "approve_request": frozenset({"program_manager"}),
    "reject_request": frozenset({"program_manager"}),
    "record_payment": frozenset({"finance"}),
}


@dataclass(frozen=True)
class Caller:
    staff_id: str
    display_name: str
    role: str
    nonprofit_id: str


def resolve_caller(conn: sqlite3.Connection, staff_id: str | None) -> Caller:
    """Resolve a trusted launcher-supplied staff id to role and nonprofit, on the server."""
    if not staff_id or not staff_id.strip():
        raise AppError(UNAUTHENTICATED, "no staff identity configured (set BRIDGE_STAFF_ID in the launcher)")
    row = conn.execute(
        "SELECT id, display_name, role, nonprofit_id FROM staff WHERE id = ?", (staff_id.strip(),)
    ).fetchone()
    if row is None:
        raise AppError(UNAUTHENTICATED, "unknown staff identity")
    return Caller(row["id"], row["display_name"], row["role"], row["nonprofit_id"])


def authorize(caller: Caller, action: str) -> None:
    allowed = TOOL_ROLES.get(action)
    if allowed is None or caller.role not in allowed:
        raise AppError(
            FORBIDDEN,
            f"role '{caller.role}' may not perform '{action}'",
            {"action": action, "role": caller.role},
        )
