"""Transport-free API router shared by the local HTTP server (app.py) and the in-browser build (Pyodide).

route() maps (method, path, query, body, staff_id) to (status, payload, session) using Service only:
no business rules live here. `session` is None (unchanged), "" (signed out) or a resolved staff id.
"""
from __future__ import annotations

import re
from typing import Any

from .. import db
from ..errors import INTERNAL, NOT_FOUND, UNAUTHENTICATED, VALIDATION_ERROR, AppError
from ..service import Service

HTTP_STATUS = {
    "UNAUTHENTICATED": 401,
    "FORBIDDEN": 403,
    "NOT_FOUND": 404,
    "VALIDATION_ERROR": 400,
    "INVALID_TRANSITION": 409,
    "INSUFFICIENT_FUNDS": 409,
    "IDEMPOTENCY_CONFLICT": 409,
    "BUSY": 503,
    "INTERNAL": 500,
}

REQUEST_PATH = re.compile(r"^/api/requests/([A-Za-z0-9-]{1,100})(?:/(approve|reject|pay))?$")


def _dump(model: Any) -> Any:
    return model.model_dump(mode="json")


def _only(data: dict, allowed: set[str]) -> None:
    unknown = sorted(set(data) - allowed)
    if unknown:
        raise AppError(VALIDATION_ERROR, "unknown fields", {"fields": unknown})


def fixtures(service: Service) -> dict:
    """Seeded identities for the demo sign-in screen."""
    conn = db.connect(service.db_path)
    try:
        staff = conn.execute(
            "SELECT s.id, s.display_name, s.role, s.nonprofit_id, n.name AS nonprofit_name"
            " FROM staff s JOIN nonprofits n ON n.id = s.nonprofit_id ORDER BY n.name,"
            " CASE s.role WHEN 'case_worker' THEN 0 WHEN 'program_manager' THEN 1 ELSE 2 END"
        ).fetchall()
        return {"staff": [dict(row) for row in staff]}
    finally:
        conn.close()


def route(
    service: Service,
    method: str,
    path: str,
    query: dict[str, list[str]] | None = None,
    body: dict | None = None,
    staff_id: str | None = None,
) -> tuple[int, Any, str | None]:
    try:
        payload, session = _route(service, method, path, query or {}, body, staff_id)
        return 200, payload, session
    except AppError as err:
        return HTTP_STATUS.get(err.code, 500), err.to_dict(), None
    except Exception:  # never leak internals; the caller logs
        return 500, AppError(INTERNAL, "internal error; nothing was changed").to_dict(), None


def _route(
    service: Service, method: str, path: str, query: dict[str, list[str]], body: dict | None, staff_id: str | None
) -> tuple[Any, str | None]:
    if method == "POST" and not isinstance(body, dict):
        raise AppError(VALIDATION_ERROR, "body must be a JSON object")
    data = body or {}

    if method == "GET" and path == "/api/fixtures":
        return fixtures(service), None
    if method == "POST" and path == "/api/session":
        _only(data, {"staff_id"})
        caller = service.caller(data.get("staff_id"))  # rejects unknown identities
        return _dump(service.whoami(caller)), caller.staff_id
    if method == "POST" and path == "/api/logout":
        return {"ok": True}, ""

    if not staff_id:
        raise AppError(UNAUTHENTICATED, "please sign in")
    caller = service.caller(staff_id)  # resolved on every request

    if method == "GET":
        if path == "/api/me":
            return _dump(service.whoami(caller)), None
        if path == "/api/funds":
            return _dump(service.list_funds(caller)), None
        if path == "/api/participants":
            return _dump(service.list_participants(caller)), None
        if path == "/api/requests":
            status = (query.get("status") or [None])[0]
            return _dump(service.list_requests(caller, status=status or None, limit=100)), None
        match = REQUEST_PATH.match(path)
        if match and match.group(2) is None:
            return _dump(service.get_request(caller, match.group(1))), None

    if method == "POST":
        if path == "/api/requests":
            _only(data, {"participant_id", "fund_id", "amount", "purpose", "idempotency_key"})
            return _dump(service.create_request(
                caller, data.get("participant_id"), data.get("fund_id"), data.get("amount"),
                data.get("purpose"), data.get("idempotency_key"),
            )), None
        match = REQUEST_PATH.match(path)
        if match and match.group(2):
            request_id, action = match.group(1), match.group(2)
            if action == "approve":
                _only(data, {"note"})
                return _dump(service.approve_request(caller, request_id, data.get("note"))), None
            if action == "reject":
                _only(data, {"reason"})
                return _dump(service.reject_request(caller, request_id, data.get("reason"))), None
            _only(data, {"note"})
            return _dump(service.record_payment(caller, request_id, data.get("note"))), None

    raise AppError(NOT_FOUND, "not found")


def browser_call(service: Service, method: str, path: str, body_json: str, staff_id: str) -> str:
    """Entry point for the Pyodide build: JSON in, JSON out ({status, payload, session})."""
    import json
    from urllib.parse import parse_qs, urlparse

    url = urlparse(path)
    body = json.loads(body_json) if body_json else None
    status, payload, session = route(service, method, url.path, parse_qs(url.query), body, staff_id or None)
    return json.dumps({"status": status, "payload": payload, "session": session})
