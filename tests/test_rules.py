"""Smoke test the §8 rules engine with synthetic rank snapshots.

Builds a throwaway SQLite DB in memory, seeds a small set of keywords +
synthetic rank_snapshots designed to trigger each rule, then asserts the
expected rules fire.

Run:
    python3 -m tests.test_rules
"""
from __future__ import annotations

import sqlite3
import sys
from datetime import date, timedelta
from pathlib import Path

# Make project root importable
sys.path.insert(0, str(Path(__file__).parent.parent))

import rules  # noqa: E402


def setup_db() -> sqlite3.Connection:
    conn = sqlite3.connect(":memory:")
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys = ON")
    schema = Path(__file__).parent.parent / "migrations" / "001_initial.sql"
    conn.executescript(schema.read_text())
    return conn


def add_kw(conn, kid: int, keyword: str, pillar: str = "postpartum", status: str = "active") -> None:
    conn.execute(
        "INSERT INTO keywords (id, keyword, pillar, intent, business_fit, "
        "search_volume, difficulty, status) "
        "VALUES (?, ?, ?, 2, 4, 1000, 30, ?)",
        (kid, keyword, pillar, status),
    )


def add_snaps(conn, keyword_id: int, url: str, weekly_positions: list[float],
              impressions: int = 200, clicks_per_week: int = 5) -> None:
    """Insert one snapshot per week, ending today."""
    end = date.today()
    for i, pos in enumerate(weekly_positions):
        d = end - timedelta(weeks=len(weekly_positions) - 1 - i)
        conn.execute(
            "INSERT INTO rank_snapshots (keyword_id, target_url, snapshot_date, "
            "position, impressions, clicks, ctr, source) "
            "VALUES (?, ?, ?, ?, ?, ?, ?, 'gsc')",
            (keyword_id, url, d.isoformat(), pos, impressions, clicks_per_week,
             clicks_per_week / impressions),
        )


def run(name: str, fn) -> None:
    try:
        fn()
        print(f"  PASS  {name}")
    except AssertionError as e:
        print(f"  FAIL  {name}: {e}")
        sys.exit(1)


def test_win_in_reach():
    conn = setup_db()
    add_kw(conn, 1, "test win-in-reach")
    add_snaps(conn, 1, "/x", [12.0, 10.0, 9.0, 8.0])  # rising from 12 → 8 (top 10)
    items = rules.rule_win_in_reach(conn)
    assert len(items) == 1, f"expected 1 action, got {len(items)}: {items}"
    assert items[0]["rule_fired"] == "WIN_IN_REACH"


def test_stagnation():
    conn = setup_db()
    add_kw(conn, 1, "test stagnation")
    add_snaps(conn, 1, "/y", [15.0, 14.5, 15.5, 15.0])  # flat in 11-20 for 3+ wks
    items = rules.rule_stagnation(conn)
    assert len(items) == 1, f"expected 1, got {len(items)}: {items}"


def test_dropping():
    conn = setup_db()
    add_kw(conn, 1, "test dropping")
    add_snaps(conn, 1, "/z", [5.0, 8.0, 12.0])  # worsening every week
    items = rules.rule_dropping(conn)
    assert len(items) == 1, f"expected 1, got {len(items)}"


def test_cannibalization():
    conn = setup_db()
    add_kw(conn, 1, "test cannibal")
    add_snaps(conn, 1, "/page-a", [10.0])
    add_snaps(conn, 1, "/page-b", [15.0])
    items = rules.rule_cannibalization(conn)
    assert len(items) == 1, f"expected 1, got {len(items)}"


def test_low_ctr():
    conn = setup_db()
    add_kw(conn, 1, "test low-ctr")
    # Top 3 should expect ~10% CTR; we'll give 1%
    add_snaps(conn, 1, "/a", [3.0, 3.0, 3.0, 3.0], impressions=500, clicks_per_week=2)
    items = rules.rule_low_ctr(conn)
    assert len(items) == 1, f"expected 1, got {len(items)}"


def test_scale_winner():
    conn = setup_db()
    add_kw(conn, 1, "test scale")
    add_snaps(conn, 1, "/w", [4.0, 4.0, 4.0, 4.0])
    items = rules.rule_scale_winner(conn)
    assert len(items) == 1, f"expected 1, got {len(items)}"


def test_cut_losses():
    conn = setup_db()
    add_kw(conn, 1, "test cut")
    # 8 weeks of position 45-50
    positions = [45.0, 47.0, 48.0, 46.0, 49.0, 50.0, 48.0, 47.0]
    add_snaps(conn, 1, "/lossy", positions)
    items = rules.rule_cut_losses(conn)
    assert len(items) == 1, f"expected 1, got {len(items)}"


def test_capture():
    conn = setup_db()
    add_kw(conn, 1, "test candidate", status="candidate")
    items = rules.rule_capture(conn)
    assert len(items) == 1, f"expected 1, got {len(items)}"


def test_no_false_positives():
    """A boring stable keyword in position 25 should fire nothing useful."""
    conn = setup_db()
    add_kw(conn, 1, "boring")
    add_snaps(conn, 1, "/boring", [25.0, 24.0, 26.0, 25.0])
    for name, fn in rules.RULES:
        items = fn(conn)
        # 25 is outside 4-10, outside 11-20, not dropping, not cannibal,
        # not top-5, not low-ctr (no 100+ impressions and pos > 5), 4 weeks
        # < 8 weeks (cut_losses needs 8), not a candidate.
        assert len(items) == 0, f"rule {name} false-fired: {items}"


if __name__ == "__main__":
    print("running rules.py smoke tests...")
    run("WIN_IN_REACH",     test_win_in_reach)
    run("STAGNATION",       test_stagnation)
    run("DROPPING",         test_dropping)
    run("CANNIBALIZATION",  test_cannibalization)
    run("LOW_CTR",          test_low_ctr)
    run("SCALE_WINNER",     test_scale_winner)
    run("CUT_LOSSES",       test_cut_losses)
    run("CAPTURE",          test_capture)
    run("no_false_positives", test_no_false_positives)
    print("\nall rules verified.")
