"""SQLite storage: schema, connections and write transactions (spec §2 Atomicity, §3)."""
from __future__ import annotations

import os
import sqlite3
from collections.abc import Iterator
from contextlib import contextmanager
from datetime import datetime, timezone
from pathlib import Path

from .errors import BUSY, INTERNAL, AppError

PROJECT_ROOT = Path(__file__).resolve().parents[2]
BUSY_TIMEOUT_MS = 5000

SCHEMA = """
CREATE TABLE nonprofits (
    id   TEXT PRIMARY KEY,
    name TEXT NOT NULL
);
CREATE TABLE staff (
    id           TEXT PRIMARY KEY,
    nonprofit_id TEXT NOT NULL REFERENCES nonprofits(id),
    display_name TEXT NOT NULL,
    role         TEXT NOT NULL CHECK (role IN ('case_worker', 'program_manager', 'finance'))
);
CREATE TABLE participants (
    id           TEXT PRIMARY KEY,
    nonprofit_id TEXT NOT NULL REFERENCES nonprofits(id),
    display_name TEXT NOT NULL
);
CREATE TABLE funds (
    id               TEXT PRIMARY KEY,
    nonprofit_id     TEXT NOT NULL REFERENCES nonprofits(id),
    name             TEXT NOT NULL,
    allocation_cents INTEGER NOT NULL CHECK (allocation_cents >= 0),
    committed_cents  INTEGER NOT NULL DEFAULT 0 CHECK (committed_cents >= 0),
    paid_cents       INTEGER NOT NULL DEFAULT 0 CHECK (paid_cents >= 0),
    CHECK (committed_cents + paid_cents <= allocation_cents)
);
CREATE TABLE requests (
    id              TEXT PRIMARY KEY,
    nonprofit_id    TEXT NOT NULL REFERENCES nonprofits(id),
    participant_id  TEXT NOT NULL REFERENCES participants(id),
    fund_id         TEXT NOT NULL REFERENCES funds(id),
    purpose         TEXT NOT NULL,
    amount_cents    INTEGER NOT NULL CHECK (amount_cents > 0),
    status          TEXT NOT NULL CHECK (status IN ('pending', 'approved', 'rejected', 'paid')),
    created_by      TEXT NOT NULL REFERENCES staff(id),
    created_at      TEXT NOT NULL,
    decided_by      TEXT REFERENCES staff(id),
    decided_at      TEXT,
    decision_note   TEXT,
    paid_by         TEXT REFERENCES staff(id),
    paid_at         TEXT,
    payment_note    TEXT,
    idempotency_key TEXT,
    UNIQUE (created_by, idempotency_key)
);
CREATE INDEX requests_by_nonprofit ON requests (nonprofit_id, created_at);
-- REQ-16: the submitted content of a request can never change.
CREATE TRIGGER requests_immutable
BEFORE UPDATE OF nonprofit_id, participant_id, fund_id, purpose, amount_cents, created_by, created_at, idempotency_key
ON requests
BEGIN
    SELECT RAISE(ABORT, 'request content is immutable');
END;
CREATE TABLE audit_events (
    id           INTEGER PRIMARY KEY AUTOINCREMENT,
    nonprofit_id TEXT NOT NULL REFERENCES nonprofits(id),
    request_id   TEXT NOT NULL REFERENCES requests(id),
    actor_id     TEXT NOT NULL REFERENCES staff(id),
    action       TEXT NOT NULL CHECK (action IN ('created', 'approved', 'rejected', 'paid')),
    at           TEXT NOT NULL,
    details_json TEXT NOT NULL DEFAULT '{}'
);
CREATE INDEX audit_by_request ON audit_events (request_id, id);
"""


def default_db_path() -> Path:
    return Path(os.environ.get("BRIDGE_DB_PATH") or PROJECT_ROOT / "data" / "bridge.db")


def now_iso() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="microseconds")


def _configure(conn: sqlite3.Connection) -> sqlite3.Connection:
    conn.row_factory = sqlite3.Row
    conn.execute(f"PRAGMA busy_timeout = {BUSY_TIMEOUT_MS}")
    conn.execute("PRAGMA foreign_keys = ON")
    return conn


def create(path: Path) -> sqlite3.Connection:
    """Create a new database file with the schema. Used only by reset."""
    path.parent.mkdir(parents=True, exist_ok=True)
    conn = _configure(sqlite3.connect(path, isolation_level=None))
    conn.execute("PRAGMA journal_mode = WAL")
    conn.executescript(SCHEMA)
    return conn


def connect(path: Path) -> sqlite3.Connection:
    """Open an existing database. Never creates one: startup and reset are separate (REQ-13)."""
    if not path.exists():
        raise AppError(INTERNAL, "database is not initialised; run: python -m bridge_mcp.reset")
    # isolation_level=None: we issue BEGIN/COMMIT ourselves.
    return _configure(sqlite3.connect(path, isolation_level=None, timeout=BUSY_TIMEOUT_MS / 1000))


@contextmanager
def write_transaction(conn: sqlite3.Connection) -> Iterator[sqlite3.Connection]:
    """One BEGIN IMMEDIATE transaction: takes the write lock up front so writers serialise.

    Any exception (including AppError) rolls back, so failed actions leave state unchanged (REQ-12).
    """
    try:
        conn.execute("BEGIN IMMEDIATE")
    except sqlite3.OperationalError as exc:
        if "locked" in str(exc) or "busy" in str(exc):
            raise AppError(BUSY, "the database is busy; nothing was changed, retry is safe") from exc
        raise
    try:
        yield conn
    except BaseException:
        conn.execute("ROLLBACK")
        raise
    else:
        conn.execute("COMMIT")
