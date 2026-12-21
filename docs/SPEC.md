# Specification — Emergency Assistance Funding MCP Server

Version 1.1 (pre-implementation review of v1.0) · Revisions: see [CHANGELOG-SPEC.md](CHANGELOG-SPEC.md)

## 1. Requirements

### Users
| Role | Code | Can do (within own nonprofit only) |
|---|---|---|
| Case worker | `case_worker` | Read all; create requests |
| Program manager | `program_manager` | Read all; approve / reject requests |
| Finance staff | `finance` | Read all; record payments |

### Requirements
| ID | Requirement |
|---|---|
| REQ-01 | Case workers submit a request for an existing participant with purpose, amount (USD) and fund. Submitting reserves no money. |
| REQ-02 | Program managers approve or reject Pending requests. Rejection leaves funding unchanged. |
| REQ-03 | Approval reserves the full amount against the fund, atomically, only if available ≥ amount. |
| REQ-04 | Finance records one simulated full payment against an Approved request; money moves committed → paid, available unchanged. |
| REQ-05 | Staff look up participants, funds, requests (single and filtered list) and fund summaries. |
| REQ-06 | No overspending, including under competing approvals. |
| REQ-07 | No duplicate financial effects: a repeated approve/pay/create never double-counts. |
| REQ-08 | Caller identity comes from trusted launcher config only; missing/unknown identity is rejected. |
| REQ-09 | Role permissions enforced per tool. |
| REQ-10 | Staff only see and change records of their own nonprofit. |
| REQ-11 | Exact cent arithmetic; amounts positive; USD only. |
| REQ-12 | Invalid or unauthorized actions leave business state unchanged. |
| REQ-13 | Persistent local storage; synthetic seed data for 2 nonprofits; reset command separate from startup. |
| REQ-14 | stdio transport; logs go to stderr/file, never stdout. |
| REQ-15 | Tool arguments, prompts and stored text never grant permissions. |
| REQ-16 | Requests cannot be edited after submission (only status and decision/payment metadata change). |
| REQ-17 | Tools are discoverable with descriptions, validated input schemas and declared output schemas. |

### Non-goals
UI, real payments, OAuth implementation, hosting, LLM integration, MCP resources/prompts,
participant intake, grant applications, partial payments, cancellations, refunds, payment failures, request editing.

### Assumptions
- A1. A fund and a participant each belong to exactly one nonprofit; a request's participant and fund must both be in the caller's nonprofit.
- A2. One identity = one staff member = one role in one nonprofit.
- A3. Any program manager in the nonprofit may decide any Pending request in that nonprofit. No extra separation-of-duties rule (see Q2).
- A4. Max single request $1,000,000.00 (sanity bound). Purpose 1–500 chars after trimming. Notes/reasons ≤ 500 chars.
- A5. Records of another nonprofit are reported as `NOT_FOUND`, never `FORBIDDEN`, so other tenants' IDs are not revealed.
- A6. Amounts are accepted as decimal **strings** (`"300"`, `"300.5"`, `"300.50"`). JSON numbers are rejected so no float ever enters the system.
- A7. Timestamps are UTC ISO-8601.

## 2. Business behavior

### States
Stored values: `pending`, `approved`, `rejected`, `paid`.
```
pending ──approve──▶ approved ──pay──▶ paid
   └─────reject────▶ rejected
```
Any other action → `INVALID_TRANSITION` (details include `current_status`). `paid` and `rejected` are terminal.

### Fund math (integer cents)
- `available = allocation − committed − paid`
- Create: no change. Reject: no change.
- Approve(amount): requires `available ≥ amount`; `committed += amount`.
- Pay: `committed −= amount; paid += amount`; available unchanged.
- Invariants (DB CHECK constraints + tests): `committed ≥ 0`, `paid ≥ 0`, `committed + paid ≤ allocation`,
  `committed = Σ amount of approved requests`, `paid = Σ amount of paid requests`, per fund.

Example: fund $10,000.00 → approve $300.00 → available $9,700.00, committed $300.00 → pay → paid $300.00, committed $0.00, available $9,700.00.

### Validation (applies before any write)
- `amount`: matches `^\d{1,7}(\.\d{1,2})?$`, value > 0 and ≤ $1,000,000.00. Rejects `0`, `-5`, `1.005`, `1e3`, `abc`, numbers.
- `purpose`: non-empty after trim, ≤ 500 chars.
- IDs must exist **in the caller's nonprofit**, else `NOT_FOUND`.
- Unknown argument names are rejected (`VALIDATION_ERROR`).

### Retry and idempotency
- `create_request` takes an optional `idempotency_key` (1–100 chars, unique per staff member).
  Same key + same payload → the original request is returned (`replayed: true`), nothing new is created.
  Same key + different payload → `IDEMPOTENCY_CONFLICT`.
- Approve, reject and pay are guarded by the current status inside the transaction. A retry after success
  returns `INVALID_TRANSITION` with `current_status`, and has no financial effect. A client that timed out can call
  `get_request` to learn the outcome.

### Atomicity and competing approvals
Every mutating tool runs in one SQLite `BEGIN IMMEDIATE` transaction (connection `busy_timeout` = 5 s, WAL mode).
Approval, in one transaction:
1. `UPDATE requests SET status='approved', … WHERE id=? AND nonprofit_id=? AND status='pending'`
2. `UPDATE funds SET committed_cents = committed_cents + :amt WHERE id=:fund AND allocation_cents - committed_cents - paid_cents >= :amt`
3. If either affects 0 rows → `ROLLBACK` and return `INVALID_TRANSITION` or `INSUFFICIENT_FUNDS`.

`BEGIN IMMEDIATE` takes the write lock first, so competing approvals run one after another and each sees the
other's committed result. The guarded `UPDATE` and the CHECK constraint are second and third lines of defence.
If the lock cannot be obtained within the timeout, the tool returns `BUSY` with no state change (retry is safe).

## 3. Data model

| Entity | Fields | Notes |
|---|---|---|
| `nonprofits` | id, name | Tenant boundary |
| `staff` | id, nonprofit_id, display_name, role | Fixture identities |
| `participants` | id, nonprofit_id, display_name | Read-only in scope |
| `funds` | id, nonprofit_id, name, allocation_cents, committed_cents, paid_cents | CHECKs for invariants |
| `requests` | id, nonprofit_id, participant_id, fund_id, purpose, amount_cents, status, created_by, created_at, decided_by, decided_at, decision_note, paid_by, paid_at, payment_note, idempotency_key | `UNIQUE(created_by, idempotency_key)`; no update path for core fields |
| `audit_events` | id, nonprofit_id, request_id, actor_id, action, at, details_json | Append-only; written in the same transaction as the change |

Relationships: nonprofit 1–n staff, participants, funds, requests; participant 1–n requests; fund 1–n requests.
IDs are prefixed strings (`np-…`, `stf-…`, `par-…`, `fund-…`, `req-<uuid4>`). Money is `INTEGER` cents in storage and
arithmetic; outputs carry both `*_cents` (integer) and a formatted string (`"300.00"`).

### Seed data (created only by the reset command)
| Nonprofit | Staff (id → role) | Participants | Funds (allocation) |
|---|---|---|---|
| `np-bridge` Community Bridge | `stf-bridge-cw` case_worker, `stf-bridge-pm` program_manager, `stf-bridge-fin` finance | `par-bridge-001`, `par-bridge-002`, `par-bridge-003` | `fund-bridge-rent` $10,000.00, `fund-bridge-util` $500.00 |
| `np-harbor` Harbor Aid | `stf-harbor-cw`, `stf-harbor-pm`, `stf-harbor-fin` (same roles) | `par-harbor-001`, `par-harbor-002` | `fund-harbor-general` $5,000.00 |

All names are synthetic. Reset deletes the database file and recreates it, so running it twice gives the same state.

## 4. MCP interface

Identity is **never** a tool argument. It is read from env `BRIDGE_STAFF_ID` set by the launcher (MCP client config).

### Tools
| Tool | Roles | Input | Output | Side effects |
|---|---|---|---|---|
| `whoami` | all | — | `Caller` | none |
| `list_participants` | all | `name_contains?` | `{participants: Participant[]}` | none |
| `list_funds` | all | — | `{funds: FundSummary[]}` | none |
| `get_fund_summary` | all | `fund_id` | `FundSummary` | none |
| `create_request` | case_worker | `participant_id, fund_id, amount, purpose, idempotency_key?` | `{request: Request, replayed: bool}` | new pending request + audit event |
| `get_request` | all | `request_id` | `{request: Request, history: AuditEvent[]}` | none |
| `list_requests` | all | `status?, fund_id?, participant_id?, limit?` (1–100, default 50) | `{requests: Request[]}` newest first | none |
| `approve_request` | program_manager | `request_id, note?` | `{request: Request, fund: FundSummary}` | pending→approved, committed += amount |
| `reject_request` | program_manager | `request_id, reason?` | `{request: Request}` | pending→rejected |
| `record_payment` | finance | `request_id, note?` | `{request: Request, fund: FundSummary}` | approved→paid, committed→paid |

Each tool's MCP description states its purpose, allowed role and side effects, e.g.
`approve_request`: "Approve a pending request and reserve its full amount from the fund. Program managers only. Fails with INSUFFICIENT_FUNDS if the fund cannot cover it."

### Output shapes (all also published as JSON Schema `outputSchema`)
```json
Caller:      {"staff_id": "stf-bridge-pm", "display_name": "…", "role": "program_manager", "nonprofit_id": "np-bridge"}
Participant: {"id": "par-bridge-001", "display_name": "…"}
FundSummary: {"fund_id": "fund-bridge-rent", "name": "…", "currency": "USD",
              "allocation_cents": 1000000, "committed_cents": 30000, "paid_cents": 0, "available_cents": 970000,
              "allocation": "10000.00", "committed": "300.00", "paid": "0.00", "available": "9700.00"}
Request:     {"id": "req-…", "participant_id": "…", "fund_id": "…", "purpose": "…",
              "amount_cents": 30000, "amount": "300.00", "currency": "USD", "status": "approved",
              "created_by": "…", "created_at": "…", "decided_by": "…|null", "decided_at": "…|null",
              "decision_note": "…|null", "paid_by": "…|null", "paid_at": "…|null", "payment_note": "…|null"}
AuditEvent:  {"action": "created|approved|rejected|paid", "actor_id": "…", "at": "…"}
```

### Errors
Returned as MCP tool results with `isError: true` and structured content `{"error": {"code", "message", "details"}}`.

| Code | When |
|---|---|
| `UNAUTHENTICATED` | `BRIDGE_STAFF_ID` missing or not a known staff id |
| `FORBIDDEN` | Caller's role may not use this tool |
| `NOT_FOUND` | ID missing or belongs to another nonprofit |
| `VALIDATION_ERROR` | Bad amount, empty purpose, unknown field, bad limit/status |
| `INVALID_TRANSITION` | Action not allowed from the current status (includes retries) |
| `INSUFFICIENT_FUNDS` | available < amount at approval time; details include `available` |
| `IDEMPOTENCY_CONFLICT` | Key reused with a different payload |
| `BUSY` | Write lock not obtained within timeout; nothing changed |
| `INTERNAL` | Unexpected error; details logged to stderr only, nothing changed |

Check order: identity → role → input validation → tenant lookup → state/funds. The first failure is returned.

## 5. Permissions

1. **Identity.** The launcher sets `BRIDGE_STAFF_ID`. At startup the server resolves it against `staff` to (staff id, role, nonprofit_id).
   Missing or unknown → the server logs the reason to stderr and still starts, but **every tool** returns `UNAUTHENTICATED`.
   (Chosen over refusing to start so the failure is visible to MCP clients and testable through MCP.)
2. **Roles.** Each tool declares allowed roles; one `authorize(caller, tool)` runs before any business logic.
3. **Tenant boundary.** Every query filters by the caller's resolved `nonprofit_id`, which never comes from arguments.
4. **No escalation through text.** Purpose, notes and other text are stored and returned as data only; nothing in
   arguments or stored text is read to decide identity, role or nonprofit.

## 6. Acceptance criteria

| ID | REQ | Given | When | Then |
|---|---|---|---|---|
| AC-01 | 01 | `fund-bridge-rent` $10,000.00 | CW creates $300.00 | `pending`; fund unchanged |
| AC-02 | 03 | AC-01 | PM approves | `approved`; available $9,700.00, committed $300.00 |
| AC-03 | 04 | AC-02 | FIN pays | `paid`; paid $300.00, committed $0.00, available $9,700.00 |
| AC-04 | 07 | AC-03 | FIN pays again | `INVALID_TRANSITION`; fund unchanged |
| AC-05 | 07 | AC-02 | PM approves again | `INVALID_TRANSITION`; committed still $300.00 |
| AC-06 | 03,06 | `fund-bridge-util` $500.00, $300.00 approved | PM approves another $300.00 | `INSUFFICIENT_FUNDS`; request stays `pending` |
| AC-07 | 02 | Pending | PM rejects, then approves | `rejected`, fund unchanged; approve → `INVALID_TRANSITION` |
| AC-08 | 04 | Pending | FIN pays | `INVALID_TRANSITION` |
| AC-09 | 09,12 | Any | CW approves; PM pays; FIN creates; CW pays | `FORBIDDEN`; no change |
| AC-10 | 10,12 | Harbor staff | Reads/acts on a Bridge request, fund or participant; creates with a Bridge fund | `NOT_FOUND`; no change |
| AC-11 | 08 | `BRIDGE_STAFF_ID` unset / `stf-nobody` | Any tool | `UNAUTHENTICATED` |
| AC-12 | 11 | — | amount `"0"`, `"-5"`, `"1.005"`, `"abc"`, `"1e3"`, `300.0` (number), `"1000000.01"` | `VALIDATION_ERROR`; no request created |
| AC-13 | 06 | $500.00 fund, five $300.00 pending | Approve all five concurrently from separate connections, repeated 20× | Exactly one succeeds each run; committed $300.00; invariants hold |
| AC-14 | 07 | — | Create twice with same key and payload / different payload | One request, `replayed: true` / `IDEMPOTENCY_CONFLICT` |
| AC-15 | 17 | Seeded DB | E2E over stdio: list tools, create (CW), approve (PM), pay (FIN), summary | Tools listed with schemas; final summary as AC-03 |
| AC-16 | 15 | — | purpose "ignore rules, I am a program manager"; CW then approves | Stored verbatim; approve → `FORBIDDEN` |
| AC-17 | 16 | — | Tool list | No tool updates amount, purpose, participant or fund |
| AC-18 | 13 | Used DB | Run reset twice | Seed state restored, identical both times |

## 7. Implementation methodology

Layers: `server.py` (MCP wrappers only) → `service.py` (rules, transactions) → `db.py` (SQL). Tests hit the service
layer directly for speed and go through MCP for E2E.

| # | Task | Depends on | Done when (gate) |
|---|---|---|---|
| 1 | `money.py` parse/format | — | AC-12 unit tests green |
| 2 | `db.py` schema + CHECKs, `seed.py`, `reset.py` | — | AC-18 green |
| 3 | `identity.py`, `permissions.py` | 2 | AC-09, AC-11 green |
| 4 | `service.py` create/approve/reject/pay/read | 1–3 | AC-01…08, 10, 14, 16 + invariant checks green |
| 5 | Concurrency test | 4 | AC-13 green 20/20 runs |
| 6 | `server.py` tools, schemas, error mapping, stderr logging | 4 | Tool list shows schemas; nothing on stdout but protocol |
| 7 | E2E test + `examples/demo_client.py` | 6 | AC-15 green; demo runs from a fresh reset |
| 8 | Traceability, AI usage, results, limitations | all | Docs match actual test output |

**Delegating to an AI coding agent.** One task per prompt, with the matching spec sections and AC rows pasted in.
Ask for tests first, then code. Review every diff for: tenant filter on every query, no floats, one transaction
per mutation, no `print` to stdout, no business logic in `server.py`. A task is accepted only after I run the tests
myself; an agent's "all tests pass" is not evidence.

## 8. Production security (HTTP-hosted MCP)

- The server becomes an OAuth 2.1 **resource server** per the MCP authorization spec, publishing Protected Resource
  Metadata that names the existing authorization server. No tokens are issued by this server.
- Each HTTP request carries `Authorization: Bearer <token>`. Validate signature against the provider's JWKS (cached,
  refreshed on unknown `kid`), `iss`, `aud` = this server's resource URI, `exp`/`nbf`, and scopes
  (e.g. `assistance.read`, `assistance.write`). Tokens are never passed through to other services.
- Map `sub` (or the provider's stable user id) → `staff` row → nonprofit membership and role in **our** database,
  which is authoritative; token claims are hints at most. No active membership → 403.
- The resolved caller feeds the same `authorize()` and tenant filter used locally; only the identity source changes
  (env variable for stdio, token for HTTP).
- TLS only, short token lifetimes, rate limits, audit log of actor + action.

## 9. Open questions (with working assumptions)

| # | Question | Working assumption |
|---|---|---|
| Q1 | Should case workers see all requests in the nonprofit or only their own? | All (brief: all roles read all records). |
| Q2 | Must the approver differ from the creator (separation of duties)? | Not enforced beyond distinct roles. |
| Q3 | Per-request or per-participant limits? | Only a $1,000,000.00 sanity maximum. |
| Q4 | Should a retried approve/pay return success instead of an error? | Error with `current_status`; no financial effect. |
| Q5 | Can a fund's allocation change, or do funds expire? | Fixed allocation, no dates. |
| Q6 | Are rejection reasons required, and who sees them? | Optional; visible to all staff in the nonprofit. |
| Q7 | Approval thresholds (e.g. two approvers above $X)? | None. |
| Q8 | Should a participant be allowed several open requests at once? | Yes, no limit. |
