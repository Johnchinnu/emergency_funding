"""Local web dashboard: a JSON API over Service plus one static page. Standard library only.

This is an optional extra; the brief's deliverable is the MCP server. The same Service methods run here,
so roles, nonprofit isolation, validation and atomic approvals behave exactly as over MCP.

Identity: a demo sign-in picks one of the seeded fixture identities and stores its id in an HttpOnly,
SameSite=Strict cookie. The server resolves it to role and nonprofit on every request, exactly like
BRIDGE_STAFF_ID for MCP. Request bodies never carry identity. Binds to 127.0.0.1 only.

    python -m bridge_mcp.reset
    python -m bridge_mcp.webui            # http://127.0.0.1:8765
"""
from __future__ import annotations

import argparse
import json
import logging
import re
import sys
from http import HTTPStatus
from http.cookies import SimpleCookie
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any
from urllib.parse import parse_qs, urlparse

from .. import db
from ..errors import INTERNAL, UNAUTHENTICATED, VALIDATION_ERROR, AppError
from ..permissions import Caller
from ..service import Service

log = logging.getLogger("bridge_mcp.webui")
STATIC = Path(__file__).with_name("static")
COOKIE = "bridge_staff"
MAX_BODY = 16_384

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

REQUEST_ACTION = re.compile(r"^/api/requests/([A-Za-z0-9-]{1,100})(?:/(approve|reject|pay))?$")


def _dump(model: Any) -> Any:
    return model.model_dump(mode="json")


def fixtures(service: Service) -> dict:
    """Seeded identities for the demo sign-in screen."""
    conn = db.connect(service.db_path)
    try:
        staff = conn.execute(
            "SELECT s.id, s.display_name, s.role, s.nonprofit_id, n.name AS nonprofit_name"
            " FROM staff s JOIN nonprofits n ON n.id = s.nonprofit_id ORDER BY n.name, CASE s.role WHEN 'case_worker' THEN 0 WHEN 'program_manager' THEN 1 ELSE 2 END"
        ).fetchall()
        return {"staff": [dict(row) for row in staff]}
    finally:
        conn.close()


def make_handler(service: Service) -> type[BaseHTTPRequestHandler]:
    class Handler(BaseHTTPRequestHandler):
        server_version = "BridgeWeb/1.0"

        # ---------- plumbing ----------
        def log_message(self, fmt: str, *args: Any) -> None:  # to stderr via logging, not stdout
            log.info("%s - %s", self.address_string(), fmt % args)

        def _send(self, status: int, body: bytes, content_type: str, headers: dict[str, str] | None = None) -> None:
            self.send_response(status)
            self.send_header("Content-Type", content_type)
            self.send_header("Content-Length", str(len(body)))
            self.send_header("Cache-Control", "no-store")
            self.send_header("X-Content-Type-Options", "nosniff")
            self.send_header("Referrer-Policy", "no-referrer")
            for key, value in (headers or {}).items():
                self.send_header(key, value)
            self.end_headers()
            self.wfile.write(body)

        def _json(self, status: int, payload: Any, headers: dict[str, str] | None = None) -> None:
            self._send(status, json.dumps(payload).encode(), "application/json; charset=utf-8", headers)

        def _error(self, err: AppError) -> None:
            self._json(HTTP_STATUS.get(err.code, 500), err.to_dict())

        def _body(self) -> dict:
            if "application/json" not in (self.headers.get("Content-Type") or ""):
                # Forces a CORS preflight for cross-site requests; with SameSite=Strict this blocks CSRF.
                raise AppError(VALIDATION_ERROR, "Content-Type must be application/json")
            length = int(self.headers.get("Content-Length") or 0)
            if length > MAX_BODY:
                raise AppError(VALIDATION_ERROR, "request body too large")
            raw = self.rfile.read(length) if length else b"{}"
            try:
                data = json.loads(raw or b"{}")
            except json.JSONDecodeError as exc:
                raise AppError(VALIDATION_ERROR, "body must be valid JSON") from exc
            if not isinstance(data, dict):
                raise AppError(VALIDATION_ERROR, "body must be a JSON object")
            return data

        def _caller(self) -> Caller:
            cookie = SimpleCookie(self.headers.get("Cookie") or "")
            staff_id = cookie[COOKIE].value if COOKIE in cookie else None
            if not staff_id:
                raise AppError(UNAUTHENTICATED, "please sign in")
            return service.caller(staff_id)

        @staticmethod
        def _only(data: dict, allowed: set[str]) -> None:
            unknown = sorted(set(data) - allowed)
            if unknown:
                raise AppError(VALIDATION_ERROR, "unknown fields", {"fields": unknown})

        def _dispatch(self, method: str) -> None:
            url = urlparse(self.path)
            try:
                if method == "GET" and url.path in ("/", "/index.html"):
                    body = (STATIC / "index.html").read_bytes()
                    self._send(
                        200, body, "text/html; charset=utf-8",
                        {"Content-Security-Policy": (
                            "default-src 'self'; script-src 'self' 'unsafe-inline'; "
                            "style-src 'self' 'unsafe-inline' https://fonts.googleapis.com; "
                            "font-src https://fonts.gstatic.com; img-src 'self' data:; "
                            "connect-src 'self'; frame-ancestors 'none'"
                        )},
                    )
                    return
                if not url.path.startswith("/api/"):
                    self._json(404, {"error": {"code": "NOT_FOUND", "message": "not found", "details": {}}})
                    return
                payload = self._route(method, url.path, parse_qs(url.query))
                if isinstance(payload, tuple):
                    self._json(200, payload[0], payload[1])
                else:
                    self._json(200, payload)
            except AppError as err:
                self._error(err)
            except Exception:
                log.exception("unexpected error")
                self._error(AppError(INTERNAL, "internal error; nothing was changed"))

        def do_GET(self) -> None:  # noqa: N802
            self._dispatch("GET")

        def do_POST(self) -> None:  # noqa: N802
            self._dispatch("POST")

        # ---------- routes ----------
        def _route(self, method: str, path: str, query: dict[str, list[str]]) -> Any:
            if method == "GET" and path == "/api/fixtures":
                return fixtures(service)

            if method == "POST" and path == "/api/session":
                data = self._body()
                self._only(data, {"staff_id"})
                caller = service.caller(data.get("staff_id"))  # rejects unknown identities
                cookie = f"{COOKIE}={caller.staff_id}; Path=/; HttpOnly; SameSite=Strict"
                return _dump(service.whoami(caller)), {"Set-Cookie": cookie}

            if method == "POST" and path == "/api/logout":
                return {"ok": True}, {"Set-Cookie": f"{COOKIE}=; Path=/; Max-Age=0; HttpOnly; SameSite=Strict"}

            caller = self._caller()

            if method == "GET":
                if path == "/api/me":
                    return _dump(service.whoami(caller))
                if path == "/api/funds":
                    return _dump(service.list_funds(caller))
                if path == "/api/participants":
                    return _dump(service.list_participants(caller))
                if path == "/api/requests":
                    status = (query.get("status") or [None])[0]
                    return _dump(service.list_requests(caller, status=status or None, limit=100))
                match = REQUEST_ACTION.match(path)
                if match and match.group(2) is None:
                    return _dump(service.get_request(caller, match.group(1)))

            if method == "POST":
                data = self._body()
                if path == "/api/requests":
                    self._only(data, {"participant_id", "fund_id", "amount", "purpose", "idempotency_key"})
                    return _dump(service.create_request(
                        caller, data.get("participant_id"), data.get("fund_id"), data.get("amount"),
                        data.get("purpose"), data.get("idempotency_key"),
                    ))
                match = REQUEST_ACTION.match(path)
                if match and match.group(2):
                    request_id, action = match.group(1), match.group(2)
                    if action == "approve":
                        self._only(data, {"note"})
                        return _dump(service.approve_request(caller, request_id, data.get("note")))
                    if action == "reject":
                        self._only(data, {"reason"})
                        return _dump(service.reject_request(caller, request_id, data.get("reason")))
                    self._only(data, {"note"})
                    return _dump(service.record_payment(caller, request_id, data.get("note")))

            raise AppError("NOT_FOUND", "not found")

    return Handler


def make_server(db_path: Path, port: int = 8765, host: str = "127.0.0.1") -> ThreadingHTTPServer:
    return ThreadingHTTPServer((host, port), make_handler(Service(db_path)))


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Community Bridge local web dashboard")
    parser.add_argument("--port", type=int, default=8765)
    args = parser.parse_args(argv)
    logging.basicConfig(level=logging.INFO, stream=sys.stderr, format="%(asctime)s %(levelname)s %(message)s")
    path = db.default_db_path()
    if not path.exists():
        print("Database not found. Run: python -m bridge_mcp.reset", file=sys.stderr)
        return 1
    server = make_server(path, args.port)
    print(f"Community Bridge dashboard: http://127.0.0.1:{args.port}  (Ctrl+C to stop)", file=sys.stderr)
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        server.server_close()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
