# Community Bridge — Emergency Assistance Funding (MCP Server)

Bonterra engineering take-home. A headless **MCP server** that lets nonprofit staff submit,
approve/reject and pay emergency-assistance requests against grant funds, without overspending,
without duplicate financial effects, and without crossing nonprofit boundaries.

**Live demo of the optional dashboard:** https://johnchinnu.github.io/emergency_funding/
(no install; the real Python service runs in your browser with synthetic data, so each visitor has a private copy
that resets on reload. First load downloads Python, about 10–20 seconds.)

The specification came first: [docs/SPEC.md](docs/SPEC.md) v1.0 was committed before any code, revised to
v1.1 after review, with every change logged in [docs/CHANGELOG-SPEC.md](docs/CHANGELOG-SPEC.md).

## Deliverables map

| Brief asks for | Where it lives |
|---|---|
| Initial specification, implementation plan, revisions | [docs/SPEC.md](docs/SPEC.md) (§7 = plan), [docs/CHANGELOG-SPEC.md](docs/CHANGELOG-SPEC.md), git history |
| Working server, pinned dependencies, seed/reset | `src/bridge_mcp/`, `pyproject.toml`, `requirements.lock`, `python -m bridge_mcp.reset` |
| Tests and exact commands | `tests/`, "Run" below, actual output in [docs/test-results.txt](docs/test-results.txt) |
| MCP client config and demo script | [examples/mcp_client_config.json](examples/mcp_client_config.json), [examples/demo_client.py](examples/demo_client.py), output in [docs/demo-output.txt](docs/demo-output.txt) |
| Manual verification checklist | "How to verify" below |
| Requirement → implementation → test mapping | [docs/TRACEABILITY.md](docs/TRACEABILITY.md) |
| AI workflow evidence | [docs/AI-USAGE.md](docs/AI-USAGE.md) |
| Time spent, limitations, deferred work | "Submission notes" below |

## Design in one minute

- **Stack:** Python 3.12, official MCP SDK `mcp==2.4.0` (`MCPServer`), SQLite (stdlib), pydantic, pytest. All free and open source.
- **Layers:** `server.py` (MCP tools, thin) → `service.py` (business rules) → `db.py` (SQLite). `permissions.py` resolves identity and roles; `money.py` handles cents.
- **Money:** integer cents everywhere. Amounts come in as decimal strings (`"300.00"`); JSON numbers are rejected so a float never enters.
- **Atomic approval:** one `BEGIN IMMEDIATE` transaction takes the write lock, checks status, then runs a guarded
  `UPDATE funds … WHERE allocation − committed − paid ≥ amount`. A table `CHECK` is the last line of defence.
- **Identity:** `BRIDGE_STAFF_ID` set by the launcher, resolved on the server to role + nonprofit. Never a tool argument.
  Every call is checked in the order identity → role → arguments → nonprofit → state.
- **Errors:** `isError: true` with structured `{"error": {"code", "message", "details"}}`; codes in SPEC §4.
- **Logs:** stderr (plus optional `BRIDGE_LOG_FILE`); stdout carries only MCP protocol.

## Tools

`whoami`, `list_participants`, `list_funds`, `get_fund_summary`, `get_request`, `list_requests` (all roles) ·
`create_request` (case worker) · `approve_request`, `reject_request` (program manager) · `record_payment` (finance).

Seed identities: `stf-bridge-cw`, `stf-bridge-pm`, `stf-bridge-fin` (Community Bridge) and
`stf-harbor-cw`, `stf-harbor-pm`, `stf-harbor-fin` (Harbor Aid). Funds and participants: SPEC §3.

## Run (Windows PowerShell; tested on Windows 11, Python 3.12.3)

The virtual environment lives at a short path because Windows' 260-character path limit can break pip inside deep folders.

```powershell
py -3.12 -m venv $env:USERPROFILE\.venvs\emergency_funding
```

```powershell
& $env:USERPROFILE\.venvs\emergency_funding\Scripts\Activate.ps1
```

```powershell
pip install -r requirements.lock
```

```powershell
pip install -e . --no-deps
```

Reset the database to seed data (separate from startup; safe to repeat). Default path `data/bridge.db`, override with `BRIDGE_DB_PATH`:

```powershell
python -m bridge_mcp.reset
```

Run all tests (101):

```powershell
python -m pytest
```

Run the demo (discover tools → create → approve → pay → final summary, each step as the right fixture identity):

```powershell
python examples/demo_client.py
```

Start the server yourself over stdio as one identity (normally your MCP client does this using
[examples/mcp_client_config.json](examples/mcp_client_config.json); replace the paths in it):

```powershell
$env:BRIDGE_STAFF_ID="stf-bridge-cw"; python -m bridge_mcp.server
```

On macOS/Linux use `python3 -m venv ~/.venvs/emergency_funding` and `source ~/.venvs/emergency_funding/bin/activate`;
the other commands are the same. (Not tested there; `requirements.lock` includes the Windows-only `pywin32`, so on
other systems install with `pip install -e ".[test]"` instead.)

## Optional: web dashboard

> **Outside the brief's scope.** The brief lists frontend work as out of scope and not scored; the MCP server
> above is the deliverable. This dashboard was added afterwards as a customer-facing demo. It adds **no business
> rules**: it calls the same `Service` methods, so roles, nonprofit isolation, validation, idempotency and atomic
> approvals behave exactly as over MCP. Standard library only (no new dependencies).

```powershell
python -m bridge_mcp.webui
```

Then open http://127.0.0.1:8765, pick a demo profile, and create → approve → pay a request.

| Desktop (program manager) | Mobile (finance) | Request timeline |
|---|---|---|
| ![Dashboard](docs/screenshots/verify/06b-approved-300-reserved.png) | ![Mobile](docs/screenshots/dashboard-mobile.jpg) | ![Timeline](docs/screenshots/request-timeline-mobile.jpg) |

- **Identity:** a demo sign-in chooses one of the seeded fixture identities, stored in an `HttpOnly`,
  `SameSite=Strict` cookie and resolved to role + nonprofit **on the server for every request**, the same way
  `BRIDGE_STAFF_ID` works for MCP. Request bodies can't carry identity (unknown fields are rejected).
  This is a local demo, not production authentication (see SPEC §8 for that).
- **Safety:** binds to `127.0.0.1` only; JSON-only POSTs; Content-Security-Policy; all user text is escaped in the page.
- **UX:** mobile-first cards and bottom sheets, role-aware actions (case worker submits, manager approves/rejects,
  finance pays), live fund balances, a timeline per request, and a fresh idempotency key per form so a double-click
  can't create a duplicate.
- **Tests:** `tests/test_webui.py` (sign-in, forged cookie, full flow, roles, body can't change identity, cross-nonprofit).

### Hosted demo (GitHub Pages)

https://johnchinnu.github.io/emergency_funding/ — published by [.github/workflows/pages.yml](.github/workflows/pages.yml),
which runs the full test suite first and deploys only if it passes.

GitHub Pages serves static files only, so the hosted page loads [Pyodide](https://pyodide.org) (Python compiled to
WebAssembly) and runs the **same** `Service`, `db` and `webui/router.py` code in the visitor's browser against an
in-memory SQLite database seeded on load. Consequences, stated plainly:

- Each visitor gets a **private, temporary** copy of the synthetic data; nothing is shared or stored; reload resets it.
- Because everything runs client-side, the role checks protect the demo's logic but are **not a security boundary**
  (a visitor controls their own browser). That is acceptable only because the data is synthetic and private to them.
  Real deployments use the server-side model in SPEC §8.
- [tools/build_site.py](tools/build_site.py) ships only the business modules (no MCP or HTTP server code).
  Build it locally with `python tools/build_site.py` and serve `_site/` with `python -m http.server --directory _site`.

## How to verify (about 5 minutes)

Run these in order after setup. Expected results are what was observed on Windows 11 / Python 3.12.3.
Step 1 resets the data, so the numbers below match exactly.

**Command line (the MCP deliverable)**

| # | Do this | Expected result | Checks |
|---|---|---|---|
| 1 | `python -m bridge_mcp.reset` | `Database reset with seed data: …\data\bridge.db` | REQ-13 |
| 2 | `python -m pytest` | `101 passed` | all |
| 3 | `python examples/demo_client.py` | 10 tools listed; ends with `Payment retry is refused: INVALID_TRANSITION` and final summary `"paid": "300.00"`, `"committed": "0.00"`, `"available": "9700.00"` | REQ-01–05, 07, 17 |
| 4 | `python examples/check_identity.py` | `BRIDGE_STAFF_ID=None -> UNAUTHENTICATED` and `BRIDGE_STAFF_ID='stf-nobody' -> UNAUTHENTICATED` (a server log line on stderr above them is expected) | REQ-08 |

<details open>
<summary><b>Screenshots: steps 1–4</b> (real output, captured by <code>tools/capture_screenshots.py</code>)</summary>

**Step 1 — reset**<br><img src="docs/screenshots/verify/01-reset.png" alt="Step 1: reset output" width="760">

**Step 2 — tests**<br><img src="docs/screenshots/verify/02-tests.png" alt="Step 2: 100 passed" width="760">

**Step 3 — demo** (middle steps shortened; full output in [docs/demo-output.txt](docs/demo-output.txt))<br><img src="docs/screenshots/verify/03-demo.png" alt="Step 3: demo output" width="760">

**Step 4 — missing / unknown identity**<br><img src="docs/screenshots/verify/04-identity.png" alt="Step 4: UNAUTHENTICATED" width="760">

</details>


**Dashboard (optional extra)**: start it with `python -m bridge_mcp.webui`, open http://127.0.0.1:8765.
These steps use the **Utility Assistance Grant ($500.00)**, which the demo in step 3 does not touch.

| # | Do this | Expected result | Checks |
|---|---|---|---|
| 5 | Sign in as **Casey Worker**; create two requests of **$300** on Utility Assistance Grant | Both show **pending**; Utility still **$500.00 available**, $0.00 reserved | REQ-01 |
| 6 | **Switch** → **Morgan Manager**; approve one | Toast "Approved · $300.00 reserved"; Utility **$200.00 available**, **$300.00 reserved** | REQ-03 |
| 7 | Approve the other one | Error toast "Not enough left in this fund. Available $200.00, requested $300.00"; it stays **pending**; balances unchanged | REQ-06, 12 |
| 8 | **Switch** → **Finley Finance**; *Mark as paid* on the approved one | Toast "Payment recorded"; Utility **$300.00 paid**, **$0.00 reserved**, still **$200.00 available** | REQ-04 |
| 9 | Open that request (tap the card) | Timeline: Created by Casey → Approved by Morgan → Paid by Finley | REQ-05 |
| 10 | **Switch** → **Parker Programs** (Harbor Aid) | Only "General Emergency Fund"; **no** Community Bridge requests | REQ-10 |
| 11 | As any role, look for actions you shouldn't have | Case worker has no Approve/Pay buttons; finance has no Approve; manager has no Pay (the server also refuses them: `test_permissions.py`, `test_webui.py`) | REQ-09 |

<details open>
<summary><b>Screenshots: steps 5–11</b> (the real dashboard, captured by <code>tools/capture_screenshots.py</code>)</summary>

**Step 5 — sign in as Casey Worker**<br><img src="docs/screenshots/verify/05a-sign-in.png" alt="Step 5: sign-in screen" width="760">

**Step 5 — new request form ($300 on Utility Assistance Grant)**<br><img src="docs/screenshots/verify/05b-new-request-form.png" alt="Step 5: new request form" width="760">

**Step 5 — two pending requests, nothing reserved yet (Utility still $500.00)**<br><img src="docs/screenshots/verify/05c-two-pending-no-money-reserved.png" alt="Step 5: two pending requests" width="760">

**Step 6 — Morgan approves one**<br><img src="docs/screenshots/verify/06a-approve-dialog.png" alt="Step 6: approve dialog" width="760">

**Step 6 — $300.00 reserved, $200.00 available**<br><img src="docs/screenshots/verify/06b-approved-300-reserved.png" alt="Step 6: approved" width="760">

**Step 7 — second approval refused: not enough left; request stays pending**<br><img src="docs/screenshots/verify/07-insufficient-funds-refused.png" alt="Step 7: insufficient funds" width="760">

**Step 8 — Finley pays: $300.00 paid, $0.00 reserved, still $200.00 available**<br><img src="docs/screenshots/verify/08-paid-available-unchanged.png" alt="Step 8: paid" width="760">

**Step 9 — timeline: Created → Approved → Paid**<br><img src="docs/screenshots/verify/09-timeline.png" alt="Step 9: timeline" width="760">

**Step 10 — Harbor Aid sees only its own fund and no Community Bridge requests**<br><img src="docs/screenshots/verify/10-harbor-aid-isolation.png" alt="Step 10: Harbor Aid isolation" width="760">

**Step 11 — case worker view has no Approve/Pay buttons**<br><img src="docs/screenshots/verify/11-case-worker-no-approve-buttons.png" alt="Step 11: case worker actions" width="760">

</details>

To regenerate every screenshot from a fresh run (uses temporary databases; your data is untouched):

```powershell
pip install playwright==1.66.1
```

```powershell
python tools/capture_screenshots.py
```

It drives the installed Microsoft Edge (`--browser chrome` for Chrome) and fails if any expected result is not on screen,
so it doubles as an automated UI check. Playwright is a dev-only tool and is not in `requirements.lock`.


If a result differs, run `python -m pytest -x -q` and look the failing test up in [docs/TRACEABILITY.md](docs/TRACEABILITY.md).

## Submission notes

- **Actual time spent:** _fill in your real total active time, including the spec, AI interaction, coding and tests._
- **Test results:** 101 passed, 0 failed, 0 skipped, on Windows 11 / Python 3.12.3 ([docs/test-results.txt](docs/test-results.txt)).
  The demo ran successfully ([docs/demo-output.txt](docs/demo-output.txt)). Not run: macOS/Linux, and a real
  AI client such as Claude Desktop (the protocol is exercised by the SDK's stdio client instead).

### Known limitations
- One identity per server process (by design for stdio); switching roles means another configured server entry.
- SQLite serialises all writes, which is correct and simple but limits write throughput; fine for this scale.
- Retried approve/pay returns `INVALID_TRANSITION` with `current_status` rather than a replayed success (SPEC Q4).
- No pagination cursor on `list_requests` (limit only, max 100).
- Audit history stores actions but is not exposed for search beyond `get_request`.
- `requirements.lock` was generated on Windows.

### Next priorities
1. Confirm open questions SPEC §9 with the business (especially Q2 separation of duties and Q4 retry semantics).
2. HTTP transport with OAuth resource-server token validation (SPEC §8), reusing the same `authorize` and tenant filters.
3. Cursor pagination and date filters on `list_requests`.
4. Postgres with row-level locking if write volume grows.
