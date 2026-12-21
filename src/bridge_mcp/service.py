"""Business rules (spec §2). Every method: authorize -> validate input -> tenant lookup -> state/funds.

Each mutation runs in one BEGIN IMMEDIATE transaction; any AppError rolls it back (REQ-12).
Every query filters by the caller's nonprofit, which never comes from arguments (REQ-10).
"""
from __future__ import annotations

import json
import sqlite3
import uuid
from pathlib import Path

from . import db
from .errors import (
    IDEMPOTENCY_CONFLICT,
    INSUFFICIENT_FUNDS,
    INVALID_TRANSITION,
    NOT_FOUND,
    VALIDATION_ERROR,
    AppError,
)
from .models import (
    AuditEvent,
    CallerOut,
    CreateRequestResult,
    DecisionResult,
    FundEffectResult,
    FundList,
    FundSummary,
    Participant,
    ParticipantList,
    Request,
    RequestDetail,
    RequestList,
)
from .money import format_cents, parse_amount
from .permissions import Caller, authorize, resolve_caller

MAX_TEXT = 500
MAX_KEY = 100
STATUSES = ("pending", "approved", "rejected", "paid")


# ---------- validation helpers ----------

def _required_text(value: object, field: str, max_len: int = MAX_TEXT) -> str:
    if not isinstance(value, str) or not value.strip():
        raise AppError(VALIDATION_ERROR, f"{field} must be a non-empty string", {"field": field})
    text = value.strip()
    if len(text) > max_len:
        raise AppError(VALIDATION_ERROR, f"{field} must be at most {max_len} characters", {"field": field})
    return text


def _optional_text(value: object, field: str, max_len: int = MAX_TEXT) -> str | None:
    if value is None:
        return None
    if not isinstance(value, str):
        raise AppError(VALIDATION_ERROR, f"{field} must be a string", {"field": field})
    text = value.strip()
    if len(text) > max_len:
        raise AppError(VALIDATION_ERROR, f"{field} must be at most {max_len} characters", {"field": field})
    return text or None


def _id(value: object, field: str) -> str:
    return _required_text(value, field, max_len=100)


# ---------- row mapping ----------

def _fund(row: sqlite3.Row) -> FundSummary:
    available = row["allocation_cents"] - row["committed_cents"] - row["paid_cents"]
    return FundSummary(
        fund_id=row["id"],
        name=row["name"],
        allocation_cents=row["allocation_cents"],
        committed_cents=row["committed_cents"],
        paid_cents=row["paid_cents"],
        available_cents=available,
        allocation=format_cents(row["allocation_cents"]),
        committed=format_cents(row["committed_cents"]),
        paid=format_cents(row["paid_cents"]),
        available=format_cents(available),
    )


def _request(row: sqlite3.Row) -> Request:
    return Request(
        id=row["id"],
        participant_id=row["participant_id"],
        fund_id=row["fund_id"],
        purpose=row["purpose"],
        amount_cents=row["amount_cents"],
        amount=format_cents(row["amount_cents"]),
        status=row["status"],
        created_by=row["created_by"],
        created_at=row["created_at"],
        decided_by=row["decided_by"],
        decided_at=row["decided_at"],
        decision_note=row["decision_note"],
        paid_by=row["paid_by"],
        paid_at=row["paid_at"],
        payment_note=row["payment_note"],
    )


class Service:
    def __init__(self, db_path: Path):
        self.db_path = Path(db_path)

    def _conn(self) -> sqlite3.Connection:
        return db.connect(self.db_path)

    def caller(self, staff_id: str | None) -> Caller:
        conn = self._conn()
        try:
            return resolve_caller(conn, staff_id)
        finally:
            conn.close()

    # ---------- tenant-scoped lookups ----------

    @staticmethod
    def _get_fund(conn: sqlite3.Connection, caller: Caller, fund_id: str) -> sqlite3.Row:
        row = conn.execute(
            "SELECT * FROM funds WHERE id = ? AND nonprofit_id = ?", (fund_id, caller.nonprofit_id)
        ).fetchone()
        if row is None:
            raise AppError(NOT_FOUND, "fund not found", {"fund_id": fund_id})
        return row

    @staticmethod
    def _get_request(conn: sqlite3.Connection, caller: Caller, request_id: str) -> sqlite3.Row:
        row = conn.execute(
            "SELECT * FROM requests WHERE id = ? AND nonprofit_id = ?", (request_id, caller.nonprofit_id)
        ).fetchone()
        if row is None:
            raise AppError(NOT_FOUND, "request not found", {"request_id": request_id})
        return row

    @staticmethod
    def _audit(conn: sqlite3.Connection, caller: Caller, request_id: str, action: str, details: dict) -> None:
        conn.execute(
            "INSERT INTO audit_events (nonprofit_id, request_id, actor_id, action, at, details_json)"
            " VALUES (?, ?, ?, ?, ?, ?)",
            (caller.nonprofit_id, request_id, caller.staff_id, action, db.now_iso(), json.dumps(details)),
        )

    # ---------- reads (all roles) ----------

    def whoami(self, caller: Caller) -> CallerOut:
        authorize(caller, "whoami")
        return CallerOut(
            staff_id=caller.staff_id, display_name=caller.display_name,
            role=caller.role, nonprofit_id=caller.nonprofit_id,  # type: ignore[arg-type]
        )

    def list_participants(self, caller: Caller, name_contains: str | None = None) -> ParticipantList:
        authorize(caller, "list_participants")
        needle = _optional_text(name_contains, "name_contains", 100)
        conn = self._conn()
        try:
            sql = "SELECT id, display_name FROM participants WHERE nonprofit_id = ?"
            params: list[object] = [caller.nonprofit_id]
            if needle:
                sql += " AND display_name LIKE ? ESCAPE '\\'"
                escaped = needle.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_")
                params.append(f"%{escaped}%")
            rows = conn.execute(sql + " ORDER BY id", params).fetchall()
            return ParticipantList(participants=[Participant(id=r["id"], display_name=r["display_name"]) for r in rows])
        finally:
            conn.close()

    def list_funds(self, caller: Caller) -> FundList:
        authorize(caller, "list_funds")
        conn = self._conn()
        try:
            rows = conn.execute(
                "SELECT * FROM funds WHERE nonprofit_id = ? ORDER BY id", (caller.nonprofit_id,)
            ).fetchall()
            return FundList(funds=[_fund(r) for r in rows])
        finally:
            conn.close()

    def get_fund_summary(self, caller: Caller, fund_id: str) -> FundSummary:
        authorize(caller, "get_fund_summary")
        fund_id = _id(fund_id, "fund_id")
        conn = self._conn()
        try:
            return _fund(self._get_fund(conn, caller, fund_id))
        finally:
            conn.close()

    def get_request(self, caller: Caller, request_id: str) -> RequestDetail:
        authorize(caller, "get_request")
        request_id = _id(request_id, "request_id")
        conn = self._conn()
        try:
            row = self._get_request(conn, caller, request_id)
            events = conn.execute(
                "SELECT action, actor_id, at FROM audit_events WHERE request_id = ? AND nonprofit_id = ? ORDER BY id",
                (request_id, caller.nonprofit_id),
            ).fetchall()
            return RequestDetail(
                request=_request(row),
                history=[AuditEvent(action=e["action"], actor_id=e["actor_id"], at=e["at"]) for e in events],
            )
        finally:
            conn.close()

    def list_requests(
        self,
        caller: Caller,
        status: str | None = None,
        fund_id: str | None = None,
        participant_id: str | None = None,
        limit: int | None = None,
    ) -> RequestList:
        authorize(caller, "list_requests")
        if status is not None and status not in STATUSES:
            raise AppError(VALIDATION_ERROR, f"status must be one of {', '.join(STATUSES)}", {"field": "status"})
        if limit is None:
            limit = 50
        if isinstance(limit, bool) or not isinstance(limit, int) or not 1 <= limit <= 100:
            raise AppError(VALIDATION_ERROR, "limit must be an integer from 1 to 100", {"field": "limit"})
        sql = "SELECT * FROM requests WHERE nonprofit_id = ?"
        params: list[object] = [caller.nonprofit_id]
        if status is not None:
            sql += " AND status = ?"
            params.append(status)
        if fund_id is not None:
            sql += " AND fund_id = ?"
            params.append(_id(fund_id, "fund_id"))
        if participant_id is not None:
            sql += " AND participant_id = ?"
            params.append(_id(participant_id, "participant_id"))
        sql += " ORDER BY created_at DESC, id LIMIT ?"
        params.append(limit)
        conn = self._conn()
        try:
            return RequestList(requests=[_request(r) for r in conn.execute(sql, params).fetchall()])
        finally:
            conn.close()

    # ---------- mutations ----------

    def create_request(
        self,
        caller: Caller,
        participant_id: str,
        fund_id: str,
        amount: str,
        purpose: str,
        idempotency_key: str | None = None,
    ) -> CreateRequestResult:
        """REQ-01: create a pending request. Reserves no money."""
        authorize(caller, "create_request")
        participant_id = _id(participant_id, "participant_id")
        fund_id = _id(fund_id, "fund_id")
        amount_cents = parse_amount(amount)
        purpose = _required_text(purpose, "purpose")
        key = _optional_text(idempotency_key, "idempotency_key", MAX_KEY)

        conn = self._conn()
        try:
            with db.write_transaction(conn):
                if key is not None:
                    existing = conn.execute(
                        "SELECT * FROM requests WHERE created_by = ? AND idempotency_key = ?",
                        (caller.staff_id, key),
                    ).fetchone()
                    if existing is not None:
                        same = (
                            existing["participant_id"] == participant_id
                            and existing["fund_id"] == fund_id
                            and existing["amount_cents"] == amount_cents
                            and existing["purpose"] == purpose
                        )
                        if not same:
                            raise AppError(
                                IDEMPOTENCY_CONFLICT,
                                "idempotency_key was already used with different request details",
                                {"request_id": existing["id"]},
                            )
                        return CreateRequestResult(request=_request(existing), replayed=True)

                participant = conn.execute(
                    "SELECT id FROM participants WHERE id = ? AND nonprofit_id = ?",
                    (participant_id, caller.nonprofit_id),
                ).fetchone()
                if participant is None:
                    raise AppError(NOT_FOUND, "participant not found", {"participant_id": participant_id})
                self._get_fund(conn, caller, fund_id)

                request_id = f"req-{uuid.uuid4()}"
                conn.execute(
                    "INSERT INTO requests (id, nonprofit_id, participant_id, fund_id, purpose, amount_cents,"
                    " status, created_by, created_at, idempotency_key)"
                    " VALUES (?, ?, ?, ?, ?, ?, 'pending', ?, ?, ?)",
                    (request_id, caller.nonprofit_id, participant_id, fund_id, purpose, amount_cents,
                     caller.staff_id, db.now_iso(), key),
                )
                self._audit(conn, caller, request_id, "created", {"amount_cents": amount_cents})
                row = self._get_request(conn, caller, request_id)
            return CreateRequestResult(request=_request(row), replayed=False)
        finally:
            conn.close()

    def approve_request(self, caller: Caller, request_id: str, note: str | None = None) -> FundEffectResult:
        """REQ-03/06: pending -> approved and reserve the full amount, atomically."""
        authorize(caller, "approve_request")
        request_id = _id(request_id, "request_id")
        note = _optional_text(note, "note")
        conn = self._conn()
        try:
            with db.write_transaction(conn):
                req = self._get_request(conn, caller, request_id)
                if req["status"] != "pending":
                    raise AppError(
                        INVALID_TRANSITION,
                        f"cannot approve a request that is {req['status']}",
                        {"current_status": req["status"]},
                    )
                # Guarded reservation: cannot overspend even if the status check above were bypassed.
                reserved = conn.execute(
                    "UPDATE funds SET committed_cents = committed_cents + :amt"
                    " WHERE id = :fund AND nonprofit_id = :np"
                    " AND allocation_cents - committed_cents - paid_cents >= :amt",
                    {"amt": req["amount_cents"], "fund": req["fund_id"], "np": caller.nonprofit_id},
                ).rowcount
                if reserved != 1:
                    fund = self._get_fund(conn, caller, req["fund_id"])
                    available = fund["allocation_cents"] - fund["committed_cents"] - fund["paid_cents"]
                    raise AppError(
                        INSUFFICIENT_FUNDS,
                        "the fund does not have enough available money for this request",
                        {"available": format_cents(available), "requested": format_cents(req["amount_cents"])},
                    )
                updated = conn.execute(
                    "UPDATE requests SET status = 'approved', decided_by = ?, decided_at = ?, decision_note = ?"
                    " WHERE id = ? AND nonprofit_id = ? AND status = 'pending'",
                    (caller.staff_id, db.now_iso(), note, request_id, caller.nonprofit_id),
                ).rowcount
                if updated != 1:  # defensive; unreachable while the write lock is held
                    raise AppError(INVALID_TRANSITION, "request is no longer pending", {})
                self._audit(conn, caller, request_id, "approved", {"amount_cents": req["amount_cents"]})
                result = FundEffectResult(
                    request=_request(self._get_request(conn, caller, request_id)),
                    fund=_fund(self._get_fund(conn, caller, req["fund_id"])),
                )
            return result
        finally:
            conn.close()

    def reject_request(self, caller: Caller, request_id: str, reason: str | None = None) -> DecisionResult:
        """REQ-02: pending -> rejected. Funding unchanged."""
        authorize(caller, "reject_request")
        request_id = _id(request_id, "request_id")
        reason = _optional_text(reason, "reason")
        conn = self._conn()
        try:
            with db.write_transaction(conn):
                req = self._get_request(conn, caller, request_id)
                if req["status"] != "pending":
                    raise AppError(
                        INVALID_TRANSITION,
                        f"cannot reject a request that is {req['status']}",
                        {"current_status": req["status"]},
                    )
                conn.execute(
                    "UPDATE requests SET status = 'rejected', decided_by = ?, decided_at = ?, decision_note = ?"
                    " WHERE id = ? AND nonprofit_id = ? AND status = 'pending'",
                    (caller.staff_id, db.now_iso(), reason, request_id, caller.nonprofit_id),
                )
                self._audit(conn, caller, request_id, "rejected", {})
                result = DecisionResult(request=_request(self._get_request(conn, caller, request_id)))
            return result
        finally:
            conn.close()

    def record_payment(self, caller: Caller, request_id: str, note: str | None = None) -> FundEffectResult:
        """REQ-04/07: approved -> paid, moving the amount from committed to paid exactly once."""
        authorize(caller, "record_payment")
        request_id = _id(request_id, "request_id")
        note = _optional_text(note, "note")
        conn = self._conn()
        try:
            with db.write_transaction(conn):
                req = self._get_request(conn, caller, request_id)
                if req["status"] != "approved":
                    raise AppError(
                        INVALID_TRANSITION,
                        f"cannot pay a request that is {req['status']}",
                        {"current_status": req["status"]},
                    )
                moved = conn.execute(
                    "UPDATE funds SET committed_cents = committed_cents - :amt, paid_cents = paid_cents + :amt"
                    " WHERE id = :fund AND nonprofit_id = :np AND committed_cents >= :amt",
                    {"amt": req["amount_cents"], "fund": req["fund_id"], "np": caller.nonprofit_id},
                ).rowcount
                if moved != 1:  # would mean committed totals are corrupt; refuse rather than guess
                    raise AppError("INTERNAL", "fund commitment does not cover this payment", {})
                conn.execute(
                    "UPDATE requests SET status = 'paid', paid_by = ?, paid_at = ?, payment_note = ?"
                    " WHERE id = ? AND nonprofit_id = ? AND status = 'approved'",
                    (caller.staff_id, db.now_iso(), note, request_id, caller.nonprofit_id),
                )
                self._audit(conn, caller, request_id, "paid", {"amount_cents": req["amount_cents"]})
                result = FundEffectResult(
                    request=_request(self._get_request(conn, caller, request_id)),
                    fund=_fund(self._get_fund(conn, caller, req["fund_id"])),
                )
            return result
        finally:
            conn.close()
