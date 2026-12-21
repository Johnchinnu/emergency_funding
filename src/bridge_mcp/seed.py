"""Synthetic seed data (spec §3 Seed data). All names are fictional."""
from __future__ import annotations

import sqlite3

NONPROFITS = [("np-bridge", "Community Bridge"), ("np-harbor", "Harbor Aid")]

STAFF = [
    ("stf-bridge-cw", "np-bridge", "Casey Worker", "case_worker"),
    ("stf-bridge-pm", "np-bridge", "Morgan Manager", "program_manager"),
    ("stf-bridge-fin", "np-bridge", "Finley Finance", "finance"),
    ("stf-harbor-cw", "np-harbor", "Harper Caseworker", "case_worker"),
    ("stf-harbor-pm", "np-harbor", "Parker Programs", "program_manager"),
    ("stf-harbor-fin", "np-harbor", "Rowan Ledger", "finance"),
]

PARTICIPANTS = [
    ("par-bridge-001", "np-bridge", "Alex Rivera"),
    ("par-bridge-002", "np-bridge", "Sam Okafor"),
    ("par-bridge-003", "np-bridge", "Jordan Lee"),
    ("par-harbor-001", "np-harbor", "Taylor Nguyen"),
    ("par-harbor-002", "np-harbor", "Riley Patel"),
]

FUNDS = [  # (id, nonprofit, name, allocation in cents)
    ("fund-bridge-rent", "np-bridge", "Rent Relief Grant", 1_000_000),
    ("fund-bridge-util", "np-bridge", "Utility Assistance Grant", 50_000),
    ("fund-harbor-general", "np-harbor", "General Emergency Fund", 500_000),
]


def seed(conn: sqlite3.Connection) -> None:
    conn.execute("BEGIN")
    conn.executemany("INSERT INTO nonprofits (id, name) VALUES (?, ?)", NONPROFITS)
    conn.executemany("INSERT INTO staff (id, nonprofit_id, display_name, role) VALUES (?, ?, ?, ?)", STAFF)
    conn.executemany("INSERT INTO participants (id, nonprofit_id, display_name) VALUES (?, ?, ?)", PARTICIPANTS)
    conn.executemany(
        "INSERT INTO funds (id, nonprofit_id, name, allocation_cents) VALUES (?, ?, ?, ?)", FUNDS
    )
    conn.execute("COMMIT")
