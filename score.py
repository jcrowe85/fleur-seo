"""Opportunity Score — playbook §4.

Formula:
    Opportunity = (log10(volume+1) * intent * business_fit * position_boost)
                  / max(10, difficulty)

Where position_boost = 1.5 if the keyword's latest GSC position is in [5, 20]
(low-hanging fruit — cheaper to move), else 1.0.

Priority buckets (matches worksheet labels):
    >= 2.0    →  'High'
    0.8–2.0   →  'Medium'
    < 0.8     →  'Watch'

Usage:
    python3 score.py            # recompute all
    python3 score.py --print    # also print the queue, top 20
"""
from __future__ import annotations

import argparse
import math
import sys

from db import connect


def position_boost(latest_position: float | None) -> float:
    if latest_position is None:
        return 1.0
    return 1.5 if 5 <= latest_position <= 20 else 1.0


def bucket(score: float | None) -> str:
    if score is None:
        return "Watch"
    if score >= 2.0:
        return "High"
    if score >= 0.8:
        return "Medium"
    return "Watch"


def compute(volume: int | None, difficulty: int | None,
            intent: int | None, business_fit: int | None,
            boost: float) -> float | None:
    if volume is None or difficulty is None or intent is None or business_fit is None:
        return None
    log_volume = math.log10((volume or 0) + 1)
    safe_difficulty = max(10, difficulty)
    return round((log_volume * intent * business_fit * boost) / safe_difficulty, 3)


def latest_position(conn, keyword_id: int) -> float | None:
    row = conn.execute(
        """
        SELECT position FROM rank_snapshots
        WHERE keyword_id = ?
        ORDER BY snapshot_date DESC
        LIMIT 1
        """,
        (keyword_id,),
    ).fetchone()
    return row["position"] if row else None


def recompute_all(conn) -> int:
    rows = conn.execute(
        """
        SELECT id, keyword, search_volume, difficulty, intent, business_fit
        FROM keywords
        WHERE status = 'active'
        """
    ).fetchall()

    updated = 0
    for r in rows:
        pos = latest_position(conn, r["id"])
        boost = position_boost(pos)
        score = compute(r["search_volume"], r["difficulty"], r["intent"],
                        r["business_fit"], boost)
        priority = bucket(score)
        conn.execute(
            """
            UPDATE keywords
            SET opportunity_score = ?,
                priority = ?,
                position_boost = ?,
                updated_at = CURRENT_TIMESTAMP
            WHERE id = ?
            """,
            (score, priority, boost, r["id"]),
        )
        updated += 1
    conn.commit()
    return updated


def print_queue(conn, limit: int = 20) -> None:
    rows = conn.execute(
        """
        SELECT k.keyword, k.pillar, k.opportunity_score, k.priority,
               k.position_boost, k.unverified,
               (SELECT position FROM rank_snapshots
                WHERE keyword_id = k.id
                ORDER BY snapshot_date DESC LIMIT 1) AS latest_pos
        FROM keywords k
        WHERE k.status = 'active'
        ORDER BY k.opportunity_score DESC NULLS LAST
        LIMIT ?
        """,
        (limit,),
    ).fetchall()

    print(f"\n{'Score':>6}  {'Pri':<7}  {'Pillar':<18}  {'Pos':>4}  {'Boost':>5}  {'Vfd?':<5}  Keyword")
    print("-" * 110)
    for r in rows:
        score = r["opportunity_score"]
        score_s = f"{score:.2f}" if score is not None else "  —  "
        pos = r["latest_pos"]
        pos_s = f"{pos:.0f}" if pos is not None else " — "
        vfd = "  ✓" if not r["unverified"] else " no"
        print(f"  {score_s:>6}  {r['priority'] or '-':<7}  {r['pillar']:<18}  {pos_s:>4}  {r['position_boost']:>5.2f}  {vfd:<5}  {r['keyword']}")


def main() -> int:
    p = argparse.ArgumentParser()
    p.add_argument("--print", dest="print_queue", action="store_true",
                   help="print top 20 of the prioritized queue after scoring")
    args = p.parse_args()

    conn = connect()
    try:
        n = recompute_all(conn)
        print(f"recomputed Opportunity Score for {n} active keyword(s)")
        if args.print_queue:
            print_queue(conn)
    finally:
        conn.close()
    return 0


if __name__ == "__main__":
    sys.exit(main())
