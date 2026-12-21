"""Optional web dashboard: same rules as MCP, identity only from the server-checked cookie."""
from __future__ import annotations

import http.client
import json
import threading

import pytest

from bridge_mcp.webui.app import make_server


@pytest.fixture
def web(db_path):
    server = make_server(db_path, port=0)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    yield server.server_address[1]
    server.shutdown()
    server.server_close()


class Session:
    def __init__(self, port: int):
        self.port = port
        self.cookie = ""

    def call(self, method: str, path: str, body=None, content_type="application/json"):
        conn = http.client.HTTPConnection("127.0.0.1", self.port, timeout=10)
        headers = {"Cookie": self.cookie} if self.cookie else {}
        data = None
        if body is not None:
            data = json.dumps(body).encode()
            headers["Content-Type"] = content_type
        conn.request(method, path, body=data, headers=headers)
        res = conn.getresponse()
        raw = res.read()
        set_cookie = res.getheader("Set-Cookie")
        if set_cookie:
            self.cookie = set_cookie.split(";")[0]
        conn.close()
        return res.status, (json.loads(raw) if res.getheader("Content-Type", "").startswith("application/json") else raw)

    def login(self, staff_id: str):
        status, _ = self.call("POST", "/api/session", {"staff_id": staff_id})
        assert status == 200
        return self


def test_page_is_served_with_csp(web):
    conn = http.client.HTTPConnection("127.0.0.1", web, timeout=10)
    conn.request("GET", "/")
    res = conn.getresponse()
    body = res.read()
    assert res.status == 200 and b"BridgeFund" in body
    assert "frame-ancestors 'none'" in res.getheader("Content-Security-Policy")


def test_requires_sign_in_and_rejects_unknown_identity(web):
    s = Session(web)
    assert s.call("GET", "/api/funds")[0] == 401
    status, body = s.call("POST", "/api/session", {"staff_id": "stf-nobody"})
    assert status == 401 and body["error"]["code"] == "UNAUTHENTICATED"
    s.cookie = "bridge_staff=stf-nobody"  # forged cookie is still resolved server-side
    assert s.call("GET", "/api/me")[0] == 401


def test_full_flow_and_roles(web):
    cw, pm, fin = Session(web).login("stf-bridge-cw"), Session(web).login("stf-bridge-pm"), Session(web).login("stf-bridge-fin")
    status, created = cw.call("POST", "/api/requests", {
        "participant_id": "par-bridge-001", "fund_id": "fund-bridge-rent", "amount": "300.00", "purpose": "Rent",
    })
    assert status == 200
    rid = created["request"]["id"]
    assert cw.call("POST", f"/api/requests/{rid}/approve", {})[0] == 403
    status, approved = pm.call("POST", f"/api/requests/{rid}/approve", {"note": "ok"})
    assert status == 200 and approved["fund"]["available"] == "9700.00"
    assert pm.call("POST", f"/api/requests/{rid}/approve", {})[0] == 409
    status, paid = fin.call("POST", f"/api/requests/{rid}/pay", {})
    assert status == 200 and paid["fund"]["paid"] == "300.00"
    status, detail = cw.call("GET", f"/api/requests/{rid}")
    assert [h["action"] for h in detail["history"]] == ["created", "approved", "paid"]


def test_body_cannot_change_identity_and_needs_json(web):
    cw = Session(web).login("stf-bridge-cw")
    status, body = cw.call("POST", "/api/requests", {
        "participant_id": "par-bridge-001", "fund_id": "fund-bridge-rent", "amount": "1.00", "purpose": "x",
        "staff_id": "stf-bridge-pm",
    })
    assert status == 400 and body["error"]["details"]["fields"] == ["staff_id"]
    status, _ = cw.call("POST", "/api/requests", {"purpose": "x"}, content_type="text/plain")
    assert status == 400


def test_cross_nonprofit_hidden(web):
    cw = Session(web).login("stf-bridge-cw")
    _, created = cw.call("POST", "/api/requests", {
        "participant_id": "par-bridge-001", "fund_id": "fund-bridge-rent", "amount": "5.00", "purpose": "x",
    })
    other = Session(web).login("stf-harbor-pm")
    assert other.call("GET", f"/api/requests/{created['request']['id']}")[0] == 404
    assert other.call("POST", f"/api/requests/{created['request']['id']}/approve", {})[0] == 404
    _, funds = other.call("GET", "/api/funds")
    assert [f["fund_id"] for f in funds["funds"]] == ["fund-harbor-general"]


def test_browser_entry_point_matches_http(db_path):
    """The Pyodide build calls router.browser_call; same rules, identity only from the session it returned."""
    from bridge_mcp.service import Service
    from bridge_mcp.webui.router import browser_call

    svc = Service(db_path)

    def call(method, path, body=None, staff=""):
        return json.loads(browser_call(svc, method, path, json.dumps(body) if body is not None else "", staff))

    assert call("GET", "/api/funds")["status"] == 401
    login = call("POST", "/api/session", {"staff_id": "stf-bridge-cw"})
    assert login["status"] == 200 and login["session"] == "stf-bridge-cw"
    created = call("POST", "/api/requests", {
        "participant_id": "par-bridge-001", "fund_id": "fund-bridge-util", "amount": "300.00", "purpose": "Bill",
    }, staff="stf-bridge-cw")
    rid = created["payload"]["request"]["id"]
    assert call("POST", f"/api/requests/{rid}/approve", {}, staff="stf-bridge-cw")["status"] == 403
    ok = call("POST", f"/api/requests/{rid}/approve", {}, staff="stf-bridge-pm")
    assert ok["status"] == 200 and ok["payload"]["fund"]["available"] == "200.00"
    assert call("GET", "/api/requests?status=approved", staff="stf-bridge-pm")["payload"]["requests"][0]["id"] == rid
    assert call("POST", "/api/logout", {})["session"] == ""
    assert call("POST", "/api/requests", ["not", "an", "object"], staff="stf-bridge-cw")["status"] == 400
