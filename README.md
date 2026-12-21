# Community Bridge — Emergency Assistance Funding (MCP Server)

Bonterra engineering take-home. A headless **MCP server** that lets nonprofit staff submit,
approve/reject and pay emergency-assistance requests against grant funds, without overspending,
without duplicate financial effects, and without crossing nonprofit boundaries.

> Status: **planning**. The specification ([docs/SPEC.md](docs/SPEC.md), v1.1) is written and committed
> *before* any implementation, as the brief requires. Later changes are logged in
> [docs/CHANGELOG-SPEC.md](docs/CHANGELOG-SPEC.md).

## Deliverables map

| Brief asks for | Where it lives |
|---|---|
| Initial specification + implementation plan | [docs/SPEC.md](docs/SPEC.md) (§1–§9) |
| Significant spec revisions | [docs/CHANGELOG-SPEC.md](docs/CHANGELOG-SPEC.md) |
| Working server, pinned deps, seed/reset | `src/bridge_mcp/`, `requirements.lock`, `python -m bridge_mcp.reset` |
| Tests + exact commands | `tests/`, "Run" section below |
| MCP client config / demo script | `examples/demo_client.py`, `examples/claude_desktop_config.json` |
| Requirement → code → test mapping | [docs/TRACEABILITY.md](docs/TRACEABILITY.md) |
| AI workflow evidence (3 examples) | [docs/AI-USAGE.md](docs/AI-USAGE.md) |
| Time spent, limitations, deferred work | "Submission notes" section below |

## Tech choices (why)

| Choice | Reason |
|---|---|
| **Python 3.10+** with the official `mcp` SDK (FastMCP) | Official SDK, typed tools, stdio transport built in. |
| **SQLite** (stdlib `sqlite3`) | Persistent local storage, zero setup, real transactions. |
| **Integer cents** for all money | Exact arithmetic; no floats anywhere. Input is a decimal string like `"300.00"`, parsed with `Decimal` and rejected if it has more than 2 places. |
| **`BEGIN IMMEDIATE` + conditional `UPDATE`** for approval | Approval and reservation happen in one write transaction; `UPDATE funds SET committed = committed + ? WHERE id = ? AND allocation - committed - paid >= ?` cannot overspend even under concurrency. |
| **Pydantic** models | Validated inputs and declared output schemas for every tool. |
| **pytest** | Unit, service and end-to-end (real MCP stdio client) tests. |
| Logs to **stderr / file** only | stdout is reserved for the MCP protocol. |

## Planned layout

```
bonterra-takehome/
├─ README.md
├─ docs/
│  ├─ SPEC.md               # primary deliverable, written first
│  ├─ CHANGELOG-SPEC.md     # spec revisions and why
│  ├─ TRACEABILITY.md       # REQ-ID → code → tests
│  └─ AI-USAGE.md           # 3 AI examples with evidence
├─ src/bridge_mcp/
│  ├─ server.py             # FastMCP tool definitions (thin)
│  ├─ identity.py           # BRIDGE_STAFF_ID → staff, role, nonprofit
│  ├─ permissions.py        # role → allowed actions
│  ├─ service.py            # business rules, transactions
│  ├─ db.py                 # schema, connection, migrations
│  ├─ money.py              # parse/format cents
│  ├─ models.py             # pydantic input/output schemas
│  ├─ seed.py / reset.py    # synthetic data, reset command
│  └─ errors.py             # typed error codes
├─ tests/
│  ├─ test_money.py
│  ├─ test_transitions.py
│  ├─ test_funding.py
│  ├─ test_permissions.py
│  ├─ test_concurrency.py
│  └─ test_e2e_mcp.py       # spawns server over stdio
├─ examples/
│  ├─ demo_client.py
│  └─ claude_desktop_config.json
├─ pyproject.toml
└─ requirements.lock
```

## Run (target commands — filled in as they are verified)

```powershell
python -m venv .venv
.venv\Scripts\Activate.ps1
pip install -r requirements.lock
pip install -e .
```

```powershell
python -m bridge_mcp.reset          # create/reset DB with seed data (separate from startup)
```

```powershell
$env:BRIDGE_STAFF_ID="stf-bridge-cw"; python -m bridge_mcp.server   # stdio server as a case worker
```

```powershell
pytest -v
```

```powershell
python examples/demo_client.py      # discover → create → approve → pay → summary
```

## Time-boxed plan (3 hours total)

| # | Block | Time | Done when | Gate |
|---|---|---|---|---|
| 1 | Specification (SPEC.md) | 0:00–0:50 | All 9 sections written, REQ-IDs assigned | **Commit spec before any code** |
| 2 | Skeleton: db, money, identity, seed/reset | 0:50–1:15 | `reset` builds DB; money tests pass | `pytest tests/test_money.py` green |
| 3 | Service layer: create/approve/reject/pay/summary | 1:15–1:50 | Transition + funding tests pass | Unit tests green |
| 4 | Permissions + tenant isolation | 1:50–2:05 | Role/cross-nonprofit tests pass | Tests green |
| 5 | MCP tools + schemas + concurrency test | 2:05–2:30 | Tools discoverable, concurrent approvals never overspend | Concurrency test green |
| 6 | E2E MCP test + demo client | 2:30–2:45 | Demo runs end to end over stdio | E2E test green |
| 7 | Docs: traceability, AI usage, limitations, time | 2:45–3:00 | All docs filled, real test output pasted | Fresh-clone run-through |

Hard stop at 3:00. Anything unfinished goes in "Known limitations / next priorities".

## Submission notes (fill in at the end)

- **Actual time spent:** _TBD_
- **Test results (actual output):** _TBD — paste `pytest -v` summary, including any failing or unrun checks_
- **Known limitations:** _TBD_
- **Next priorities:** _TBD_
