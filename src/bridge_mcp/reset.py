"""Create or reset the database with seed data. Separate from normal startup (REQ-13).

Usage: python -m bridge_mcp.reset [--db PATH]
"""
from __future__ import annotations

import argparse
import sys
from pathlib import Path

from . import db, seed


def reset(path: Path) -> None:
    for suffix in ("", "-wal", "-shm"):
        Path(f"{path}{suffix}").unlink(missing_ok=True)
    conn = db.create(path)
    try:
        seed.seed(conn)
    finally:
        conn.close()


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Reset the Community Bridge database to seed data.")
    parser.add_argument("--db", type=Path, default=None, help="database path (default: BRIDGE_DB_PATH or data/bridge.db)")
    args = parser.parse_args(argv)
    path = args.db or db.default_db_path()
    reset(path)
    print(f"Database reset with seed data: {path}", file=sys.stderr)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
