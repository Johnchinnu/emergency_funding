# Requirement → implementation → tests

Code paths are under `src/bridge_mcp/`; tests under `tests/`. AC = acceptance criterion in [SPEC.md §6](SPEC.md).
Actual results: [test-results.txt](test-results.txt) (100 passed, 0 failed, 0 skipped).

| REQ | What | Implementation | Tests (AC) |
|---|---|---|---|
| REQ-01 | Create pending request, no reservation | `service.create_request` | `test_workflow::test_happy_path_matches_brief_example` (AC-01) |
| REQ-02 | Approve/reject pending only; reject leaves funds | `service.approve_request`, `service.reject_request` | `test_workflow::test_reject_then_approve` (AC-07), `test_cannot_reject_approved_or_paid` |
| REQ-03 | Atomic full reservation on approval | `service.approve_request` (guarded `UPDATE funds`), `db.write_transaction` | `test_happy_path…` (AC-02), `test_insufficient_funds_leaves_request_pending` (AC-06), `test_exact_remaining_balance_can_be_approved` |
| REQ-04 | One full payment: committed → paid | `service.record_payment` | `test_happy_path…` (AC-03), `test_cannot_pay_pending_or_rejected` (AC-08), `test_paid_money_still_counts_against_fund` |
| REQ-05 | Lookups and summaries | `service.list_*`, `get_*`; tools in `server.build_server` | `test_permissions::test_all_roles_can_read`, `test_workflow::test_list_filters`, `test_name_filter_is_tenant_scoped_and_literal` |
| REQ-06 | No overspend under concurrency | `db.write_transaction` (`BEGIN IMMEDIATE`, `busy_timeout`), guarded `UPDATE`, `CHECK` in `db.SCHEMA` | `test_concurrency::test_competing_approvals_threads` ×20, `test_competing_approvals_processes` (AC-13), `test_workflow::test_db_rejects_overspend_even_if_code_is_bypassed` |
| REQ-07 | No duplicate financial effects | status checks in transaction; `idempotency_key` + `UNIQUE(created_by, idempotency_key)` | `test_pay_twice…` (AC-04), `test_approve_twice…` (AC-05), `test_idempotent_create` (AC-14), `test_concurrency::test_competing_payment_retries` |
| REQ-08 | Trusted identity; reject missing/unknown | `permissions.resolve_caller`; `server.BridgeServer.call_tool`; env `BRIDGE_STAFF_ID` | `test_permissions::test_missing_or_unknown_identity` (AC-11), `test_mcp::test_e2e_missing_and_unknown_identity` |
| REQ-09 | Role permissions per tool | `permissions.TOOL_ROLES`, `authorize` (checked in server and again in service) | `test_permissions::test_role_matrix` (AC-09), `test_mcp::test_check_order…` |
| REQ-10 | Nonprofit isolation | every query filters `nonprofit_id = caller.nonprofit_id` in `service.py` | `test_permissions::test_cross_nonprofit_is_invisible` (AC-10), E2E Harbor step |
| REQ-11 | Exact cents, positive, USD | `money.parse_amount` / `format_cents`; INTEGER columns | `test_money.py`, `test_validation::test_bad_amounts` (AC-12), `test_mcp::test_numeric_amount…` |
| REQ-12 | Failures change nothing | `db.write_transaction` rollback; validation before writes | `snapshot()` equality in AC-04/05/06/09/10/12/14 tests |
| REQ-13 | Persistence, seed, separate reset | `db.py`, `seed.py`, `reset.py`; `db.connect` never creates a file | `test_reset_is_repeatable` (AC-18), `test_mcp::test_server_without_database_reports_cleanly` |
| REQ-14 | stdio; logs not on stdout | `server.configure_logging` (stderr / `BRIDGE_LOG_FILE`) | E2E tests: protocol parses cleanly while the server logs at INFO |
| REQ-15 | Arguments/text never grant permissions | identity only from env; unknown arguments rejected in `BridgeServer.call_tool` | `test_validation::test_purpose_with_instructions_is_just_data` (AC-16), `test_mcp::test_numeric_amount_and_unknown_arguments_rejected` |
| REQ-16 | No edits after submission | no edit tool; `requests_immutable` trigger | `test_request_content_is_immutable_in_storage` (AC-17), E2E tool list equals the 10 spec tools |
| REQ-17 | Discoverable tools with schemas | `server.build_server` (docstrings, return models → `outputSchema`) | `test_mcp::test_e2e_full_flow_over_stdio` (AC-15) |

## Competing approvals: how and how verified
Each approval takes SQLite's write lock first (`BEGIN IMMEDIATE`), so approvals on any fund run one at a time,
and each sees the previous one's committed balance. The reservation `UPDATE` only succeeds if
`allocation − committed − paid ≥ amount`, and a table `CHECK` rejects any overspend that slips past code.

Verified by: 5 approvals of $300 against a $500 fund released together by a barrier on separate connections,
20 runs (always exactly 1 success, 4 `INSUFFICIENT_FUNDS`); the same with 4 separate OS processes; and a
**mutation check**: changing `BEGIN IMMEDIATE` to `BEGIN` makes the thread test fail with
`sqlite3.OperationalError: database is locked`, so the test does detect a weaker locking strategy.
