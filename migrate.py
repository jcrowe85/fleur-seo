"""Apply SQL migrations in migrations/ in lexical order.

Each migration is recorded in schema_version. Idempotent — already-applied
migrations are skipped.

Usage:
    python migrate.py
"""
from __future__ import annotations

import re
import sys
from pathlib import Path

from db import connect, DB_PATH

MIG_DIR = Path(__file__).parent / "migrations"


def applied_versions(conn) -> set[int]:
    try:
        rows = conn.execute("SELECT version FROM schema_version").fetchall()
        return {r["version"] for r in rows}
    except Exception:
        return set()


def parse_version(filename: str) -> int:
    m = re.match(r"^(\d+)_", filename)
    if not m:
        raise ValueError(f"migration filename must start with NNN_: {filename}")
    return int(m.group(1))


def main() -> int:
    DB_PATH.parent.mkdir(parents=True, exist_ok=True)
    conn = connect()

    migrations = sorted(MIG_DIR.glob("*.sql"))
    if not migrations:
        print(f"no migrations found in {MIG_DIR}")
        return 0

    done = applied_versions(conn)
    new = 0
    for path in migrations:
        version = parse_version(path.name)
        if version in done:
            print(f"  skip   {path.name} (already applied)")
            continue
        print(f"  apply  {path.name}")
        sql = path.read_text()
        conn.executescript(sql)
        conn.execute(
            "INSERT OR REPLACE INTO schema_version(version, name) VALUES (?, ?)",
            (version, path.name),
        )
        conn.commit()
        new += 1

    conn.close()
    print(f"\ndone. {new} new migration(s) applied. db: {DB_PATH}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
