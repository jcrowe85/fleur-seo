"""§8 iteration decision rules.

Each rule scans rank_snapshots (+ keywords / articles) for a specific signal
from the playbook and inserts an open row into `actions`. Re-running the same
day is idempotent (unique index on date+rule+target).

Rules implemented:
    WIN_IN_REACH     position 4–10, stable or rising over 4 weeks
    STAGNATION       position 11–20, no meaningful movement for 3+ weeks
    LINK_GAP         position 11–20 with reasonably mature content (>= 60 days)
                     — needs links, not more content
    DROPPING         position worsening week-over-week for 2+ consecutive weeks
    CANNIBALIZATION  two of our URLs ranking for the same keyword in the
                     latest window
    LOW_CTR          top 5 but CTR is < 50% of position benchmark
    SCALE_WINNER     in top 5 (act on conversion data after we wire GA4)
    CUT_LOSSES       8+ weeks of tracking and never broke position 30
    CAPTURE          keywords.status = 'candidate' (surfaced by GSC ingest)

Run:
    python3 rules.py
"""
from __future__ import annotations

import argparse
import sys
from datetime import date, timedelta
from typing import Iterable

from db import connect

# Expected CTR by SERP position (industry-ish averages, used only for LOW_CTR)
CTR_BENCHMARK = {
    1: 0.30, 2: 0.15, 3: 0.10, 4: 0.07, 5: 0.05,
}


# ─────────────────────────────────────────────────────────────
# helpers
# ─────────────────────────────────────────────────────────────
def keyword_history(conn, keyword_id: int, weeks: int = 8):
    """Latest one snapshot per ISO-week, oldest first."""
    cutoff = (date.today() - timedelta(weeks=weeks)).isoformat()
    return conn.execute(
        """
        SELECT MAX(snapshot_date) AS week_end, AVG(position) AS position,
               SUM(impressions) AS impressions, SUM(clicks) AS clicks,
               target_url
        FROM rank_snapshots
        WHERE keyword_id = ? AND snapshot_date >= ?
        GROUP BY strftime('%Y-%W', snapshot_date), target_url
        ORDER BY week_end ASC
        """,
        (keyword_id, cutoff),
    ).fetchall()


def trend(positions: list[float]) -> str:
    """Tag the trajectory: 'up' (improving), 'down' (worsening), 'flat'."""
    if len(positions) < 2:
        return "unknown"
    # GSC positions: LOWER is better, so improving means earlier > later
    delta = positions[0] - positions[-1]
    if delta > 1.5:
        return "up"
    if delta < -1.5:
        return "down"
    return "flat"


# ─────────────────────────────────────────────────────────────
# rules
# ─────────────────────────────────────────────────────────────
def rule_win_in_reach(conn) -> list[dict]:
    """Page ranks 4-10 and is stable/slowly rising."""
    out = []
    for k in conn.execute("SELECT id, keyword FROM keywords WHERE status = 'active'"):
        history = keyword_history(conn, k["id"], weeks=4)
        if len(history) < 2:
            continue
        positions = [h["position"] for h in history if h["position"] is not None]
        if not positions:
            continue
        latest = positions[-1]
        if 4 <= latest <= 10 and trend(positions) in ("up", "flat"):
            out.append({
                "rule_fired": "WIN_IN_REACH",
                "target_type": "keyword",
                "target_id": k["id"],
                "target_description": f"'{k['keyword']}' at position {latest:.0f}",
                "severity": 1,
                "description": (
                    f"WIN-IN-REACH: '{k['keyword']}' sits at position {latest:.0f}, "
                    f"trend {trend(positions)}. Refresh content depth, sharpen "
                    f"title/meta for CTR, add 2-3 internal links + 1-2 fresh backlinks. "
                    f"Small pushes move page-1 fast."
                ),
            })
    return out


def rule_stagnation(conn) -> list[dict]:
    """Position 11-20, flat for 3+ weeks."""
    out = []
    for k in conn.execute("SELECT id, keyword FROM keywords WHERE status = 'active'"):
        history = keyword_history(conn, k["id"], weeks=6)
        if len(history) < 3:
            continue
        positions = [h["position"] for h in history if h["position"] is not None]
        recent3 = positions[-3:]
        if len(recent3) < 3:
            continue
        if all(11 <= p <= 20 for p in recent3) and max(recent3) - min(recent3) < 2:
            latest = recent3[-1]
            out.append({
                "rule_fired": "STAGNATION",
                "target_type": "keyword",
                "target_id": k["id"],
                "target_description": f"'{k['keyword']}' stuck at ~{latest:.0f}",
                "severity": 1,
                "description": (
                    f"STAGNATION: '{k['keyword']}' has held position ~{latest:.0f} "
                    f"for 3+ weeks. Diagnose: is content thinner than top 3? Expand it. "
                    f"Intent mismatch? Re-angle. Under-linked? Add internal links + "
                    f"focused outreach burst. Re-publish with fresh date."
                ),
            })
    return out


def rule_link_gap(conn) -> list[dict]:
    """Position 11-20 with content that's already at least 60 days old —
    likely needs links, not more content. (Heuristic; refine when we have
    word counts and competitor depth data.)"""
    out = []
    rows = conn.execute(
        """
        SELECT k.id AS kw_id, k.keyword,
               a.id AS art_id, a.title, a.url, a.publish_date
        FROM keywords k
        LEFT JOIN articles a ON a.target_keyword_id = k.id
        WHERE k.status = 'active'
          AND a.status = 'published'
          AND a.publish_date IS NOT NULL
          AND julianday('now') - julianday(a.publish_date) >= 60
        """,
    ).fetchall()
    for r in rows:
        history = keyword_history(conn, r["kw_id"], weeks=4)
        positions = [h["position"] for h in history if h["position"] is not None]
        if not positions:
            continue
        latest = positions[-1]
        if 11 <= latest <= 20:
            out.append({
                "rule_fired": "LINK_GAP",
                "target_type": "article",
                "target_id": r["art_id"],
                "target_description": f"{r['url']} (kw: '{r['keyword']}', pos {latest:.0f})",
                "severity": 2,
                "description": (
                    f"LINK-GAP: '{r['title']}' at position {latest:.0f} for "
                    f"'{r['keyword']}'. Article is mature (60d+); content likely isn't "
                    f"the problem — authority is. Prioritize this URL in the next "
                    f"outreach cycle."
                ),
            })
    return out


def rule_dropping(conn) -> list[dict]:
    """Position worsening week over week for 2+ weeks."""
    out = []
    for k in conn.execute("SELECT id, keyword FROM keywords WHERE status = 'active'"):
        history = keyword_history(conn, k["id"], weeks=4)
        if len(history) < 3:
            continue
        positions = [h["position"] for h in history if h["position"] is not None]
        if len(positions) < 3:
            continue
        # worsening = later position is LARGER number than earlier
        if positions[-1] > positions[-2] > positions[-3]:
            out.append({
                "rule_fired": "DROPPING",
                "target_type": "keyword",
                "target_id": k["id"],
                "target_description": f"'{k['keyword']}' {positions[-3]:.0f}→{positions[-2]:.0f}→{positions[-1]:.0f}",
                "severity": 1,
                "description": (
                    f"DROPPING: '{k['keyword']}' is sliding: "
                    f"{positions[-3]:.0f} → {positions[-2]:.0f} → {positions[-1]:.0f}. "
                    f"Check for a Google update, a new/stronger competitor, technical "
                    f"issue (deindexed, broken), or cannibalization. Fix the cause, "
                    f"don't just add words."
                ),
            })
    return out


def rule_cannibalization(conn) -> list[dict]:
    """Two of our URLs ranking for the same keyword in the latest 14 days."""
    out = []
    rows = conn.execute(
        """
        SELECT k.id AS kw_id, k.keyword,
               GROUP_CONCAT(DISTINCT target_url) AS urls,
               COUNT(DISTINCT target_url) AS url_count
        FROM rank_snapshots r
        JOIN keywords k ON k.id = r.keyword_id
        WHERE r.snapshot_date >= date('now', '-14 days')
        GROUP BY k.id
        HAVING url_count >= 2
        """,
    ).fetchall()
    for r in rows:
        out.append({
            "rule_fired": "CANNIBALIZATION",
            "target_type": "keyword",
            "target_id": r["kw_id"],
            "target_description": f"'{r['keyword']}' ranks {r['url_count']} URLs",
            "severity": 1,
            "description": (
                f"CANNIBALIZATION: two URLs are competing for '{r['keyword']}': "
                f"{r['urls']}. Consolidate into the stronger page and 301-redirect "
                f"the weaker, or clearly differentiate their intents and re-link."
            ),
        })
    return out


def rule_low_ctr(conn) -> list[dict]:
    """Top 5 position but CTR < 50% of position benchmark."""
    out = []
    rows = conn.execute(
        """
        SELECT k.id, k.keyword, r.target_url,
               AVG(r.position) AS avg_pos,
               SUM(r.clicks) * 1.0 / NULLIF(SUM(r.impressions), 0) AS ctr,
               SUM(r.impressions) AS impressions
        FROM rank_snapshots r
        JOIN keywords k ON k.id = r.keyword_id
        WHERE r.snapshot_date >= date('now', '-28 days')
        GROUP BY k.id, r.target_url
        HAVING avg_pos <= 5 AND impressions >= 100
        """,
    ).fetchall()
    for r in rows:
        pos_bucket = max(1, min(5, round(r["avg_pos"])))
        expected = CTR_BENCHMARK[pos_bucket]
        if r["ctr"] is None:
            continue
        if r["ctr"] < expected * 0.5:
            out.append({
                "rule_fired": "LOW_CTR",
                "target_type": "url",
                "target_id": None,
                "target_description": f"{r['target_url']} (kw: '{r['keyword']}')",
                "severity": 2,
                "description": (
                    f"LOW-CTR: {r['target_url']} ranks ~{r['avg_pos']:.1f} for "
                    f"'{r['keyword']}' with {r['ctr']*100:.1f}% CTR (expected "
                    f"~{expected*100:.0f}%). Rewrite title + meta as click-bait-but-honest; "
                    f"add schema for rich results. The rank is fine, the click isn't."
                ),
            })
    return out


def rule_scale_winner(conn) -> list[dict]:
    """In top 5 — flag for review of conversion data + cluster expansion."""
    out = []
    rows = conn.execute(
        """
        SELECT k.id, k.keyword, AVG(r.position) AS avg_pos
        FROM rank_snapshots r
        JOIN keywords k ON k.id = r.keyword_id
        WHERE r.snapshot_date >= date('now', '-28 days')
        GROUP BY k.id
        HAVING avg_pos <= 5
        """,
    ).fetchall()
    for r in rows:
        out.append({
            "rule_fired": "SCALE_WINNER",
            "target_type": "keyword",
            "target_id": r["id"],
            "target_description": f"'{r['keyword']}' avg pos {r['avg_pos']:.1f}",
            "severity": 3,
            "description": (
                f"SCALE-WINNER candidate: '{r['keyword']}' is in top 5 "
                f"(avg {r['avg_pos']:.1f}). Verify it's converting (GA4/Shopify), "
                f"then build more cluster content around it, strengthen its "
                f"internal-link hub, and use it as the link target for the pillar."
            ),
        })
    return out


def rule_cut_losses(conn) -> list[dict]:
    """8+ weeks tracked and never broke position 30."""
    out = []
    rows = conn.execute(
        """
        SELECT k.id, k.keyword,
               MIN(r.position) AS best_pos,
               COUNT(DISTINCT strftime('%Y-%W', r.snapshot_date)) AS weeks_tracked
        FROM rank_snapshots r
        JOIN keywords k ON k.id = r.keyword_id
        WHERE k.status = 'active'
        GROUP BY k.id
        HAVING weeks_tracked >= 8 AND best_pos > 30
        """,
    ).fetchall()
    for r in rows:
        out.append({
            "rule_fired": "CUT_LOSSES",
            "target_type": "keyword",
            "target_id": r["id"],
            "target_description": f"'{r['keyword']}' best ever pos {r['best_pos']:.0f}",
            "severity": 3,
            "description": (
                f"CUT-LOSSES: '{r['keyword']}' has 8+ weeks of history and never "
                f"broke position {r['best_pos']:.0f}. Difficulty likely underestimated "
                f"or intent doesn't fit Fleur. Retire from active targeting and "
                f"reallocate effort to higher-Opportunity-Score keywords."
            ),
        })
    return out


def rule_capture(conn) -> list[dict]:
    """keywords.status = 'candidate' — usually surfaced by GSC ingest."""
    out = []
    rows = conn.execute(
        "SELECT id, keyword FROM keywords WHERE status = 'candidate'"
    ).fetchall()
    for r in rows:
        out.append({
            "rule_fired": "CAPTURE",
            "target_type": "keyword",
            "target_id": r["id"],
            "target_description": f"'{r['keyword']}' (new candidate)",
            "severity": 2,
            "description": (
                f"CAPTURE: '{r['keyword']}' appeared in GSC with measurable "
                f"impressions but isn't on the active queue. Decide: target it "
                f"(set business_fit + intent, move to active) or skip (mark retired)."
            ),
        })
    return out


# ─────────────────────────────────────────────────────────────
# runner
# ─────────────────────────────────────────────────────────────
RULES: list[tuple[str, callable]] = [
    ("WIN_IN_REACH", rule_win_in_reach),
    ("STAGNATION", rule_stagnation),
    ("LINK_GAP", rule_link_gap),
    ("DROPPING", rule_dropping),
    ("CANNIBALIZATION", rule_cannibalization),
    ("LOW_CTR", rule_low_ctr),
    ("SCALE_WINNER", rule_scale_winner),
    ("CUT_LOSSES", rule_cut_losses),
    ("CAPTURE", rule_capture),
]


def insert_actions(conn, items: Iterable[dict]) -> int:
    today = date.today().isoformat()
    inserted = 0
    for it in items:
        try:
            conn.execute(
                """
                INSERT INTO actions
                    (generated_date, rule_fired, target_type, target_id,
                     target_description, severity, description, status)
                VALUES (?, ?, ?, ?, ?, ?, ?, 'open')
                """,
                (today, it["rule_fired"], it["target_type"], it["target_id"],
                 it["target_description"], it["severity"], it["description"]),
            )
            inserted += 1
        except Exception as e:
            # uniq_actions_daily will reject duplicates — that's expected on re-runs
            if "UNIQUE constraint" not in str(e):
                print(f"  warn  insert failed: {e}", file=sys.stderr)
    return inserted


def main() -> int:
    p = argparse.ArgumentParser()
    p.add_argument("--dry-run", action="store_true",
                   help="print what would fire without inserting")
    args = p.parse_args()

    conn = connect()
    try:
        totals = {}
        all_items = []
        for name, fn in RULES:
            items = fn(conn)
            totals[name] = len(items)
            all_items.extend(items)

        if args.dry_run:
            for it in all_items:
                print(f"  {it['rule_fired']:18}  {it['target_description']}")
        else:
            inserted = insert_actions(conn, all_items)
            conn.commit()
            print(f"§8 rule pass complete. {inserted} new action(s) opened today.")

        print("\n  by rule:")
        for name, n in totals.items():
            print(f"    {name:18}  {n}")
    finally:
        conn.close()
    return 0


if __name__ == "__main__":
    sys.exit(main())
