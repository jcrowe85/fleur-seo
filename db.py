"""SQLite connection helpers.

All access to data/fleur_seo.db goes through `connect()` so foreign keys and
row-as-dict behavior are consistent everywhere.
"""
from __future__ import annotations

import os
import sqlite3
from contextlib import contextmanager
from pathlib import Path
from typing import Iterator

from dotenv import load_dotenv

BASE = Path(__file__).parent.resolve()
load_dotenv(BASE / ".env")

DB_PATH = BASE / os.environ.get("FLEUR_SEO_DB", "data/fleur_seo.db")


def connect() -> sqlite3.Connection:
    conn = sqlite3.connect(DB_PATH, detect_types=sqlite3.PARSE_DECLTYPES)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys = ON")
    return conn


@contextmanager
def transaction() -> Iterator[sqlite3.Connection]:
    """Context manager: commits on success, rolls back on exception."""
    conn = connect()
    try:
        yield conn
        conn.commit()
    except Exception:
        conn.rollback()
        raise
    finally:
        conn.close()


def touch_updated(conn: sqlite3.Connection, table: str, row_id: int) -> None:
    conn.execute(
        f"UPDATE {table} SET updated_at = CURRENT_TIMESTAMP WHERE id = ?",
        (row_id,),
    )
