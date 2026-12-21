"""Local web dashboard: HTTP transport over router.route() plus one static page. Standard library only.

This is an optional extra; the brief's deliverable is the MCP server. Routes call the same Service methods,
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
import sys
from http.cookies import SimpleCookie
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any
from urllib.parse import parse_qs, urlparse

from .. import db
from ..errors import VALIDATION_ERROR, AppError
from ..service import Service
from .router import HTTP_STATUS, route

log = logging.getLogger("bridge_mcp.webui")
STATIC = Path(__file__).with_name("static")
COOKIE = "bridge_staff"
MAX_BODY = 16_384
CSP = (
    "default-src 'self'; script-src 'self' 'unsafe-inline'; "
    "style-src 'self' 'unsafe-inline' https://fonts.googleapis.com; "
    "font-src https://fonts.gstatic.com; img-src 'self' data:; connect-src 'self'; frame-ancestors 'none'"
)


def make_handler(service: Service) -> type[BaseHTTPRequestHandler]:
    class Handler(BaseHTTPRequestHandler):
        server_version = "BridgeWeb/1.0"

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

        def _body(self) -> dict:
            if "application/json" not in (self.headers.get("Content-Type") or ""):
                # Forces a CORS preflight for cross-site requests; with SameSite=Strict this blocks CSRF.
                raise AppError(VALIDATION_ERROR, "Content-Type must be application/json")
            length = int(self.headers.get("Content-Length") or 0)
            if length > MAX_BODY:
                raise AppError(VALIDATION_ERROR, "request body too large")
            raw = self.rfile.read(length) if length else b"{}"
            try:
                return json.loads(raw or b"{}")
            except json.JSONDecodeError as exc:
                raise AppError(VALIDATION_ERROR, "body must be valid JSON") from exc

        def _staff_id(self) -> str | None:
            cookie = SimpleCookie(self.headers.get("Cookie") or "")
            return cookie[COOKIE].value if COOKIE in cookie else None

        def _dispatch(self, method: str) -> None:
            url = urlparse(self.path)
            if method == "GET" and url.path in ("/", "/index.html"):
                self._send(200, (STATIC / "index.html").read_bytes(), "text/html; charset=utf-8",
                           {"Content-Security-Policy": CSP})
                return
            if not url.path.startswith("/api/"):
                self._json(404, {"error": {"code": "NOT_FOUND", "message": "not found", "details": {}}})
                return
            try:
                body = self._body() if method == "POST" else None
            except AppError as err:
                self._json(HTTP_STATUS.get(err.code, 500), err.to_dict())
                return
            status, payload, session = route(service, method, url.path, parse_qs(url.query), body, self._staff_id())
            if status == 500:
                log.error("internal error on %s %s", method, url.path)
            headers = {}
            if session is not None:
                if session:
                    headers["Set-Cookie"] = f"{COOKIE}={session}; Path=/; HttpOnly; SameSite=Strict"
                else:
                    headers["Set-Cookie"] = f"{COOKIE}=; Path=/; Max-Age=0; HttpOnly; SameSite=Strict"
            self._json(status, payload, headers)

        def do_GET(self) -> None:  # noqa: N802
            self._dispatch("GET")

        def do_POST(self) -> None:  # noqa: N802
            self._dispatch("POST")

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
