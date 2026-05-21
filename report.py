"""Daily markdown report generator.

Writes reports/YYYY-MM-DD-daily.md summarizing what the loop did, what's
awaiting human/derm decision, rank movers, §8 actions opened today, and
the headline counts.

Usage:
    python3 report.py                       # write today's report
    python3 report.py --date 2026-05-20     # backfill a specific date
"""
from __future__ import annotations

import argparse
import sys
from datetime import date, datetime, timedelta
from pathlib import Path

from db import connect

BASE = Path(__file__).parent.resolve()
REPORTS_DIR = BASE / "reports"


# ─────────────────────────────────────────────────────────────
# data fetchers
# ─────────────────────────────────────────────────────────────
def queue_head(conn, n: int = 5):
    return conn.execute(
        """
        SELECT keyword, pillar, opportunity_score, priority, unverified
        FROM keywords
        WHERE status = 'active'
        ORDER BY opportunity_score DESC NULLS LAST
        LIMIT ?
        """,
        (n,),
    ).fetchall()


def actions_today(conn, today: str):
    return conn.execute(
        """
        SELECT rule_fired, severity, target_description, description
        FROM actions
        WHERE generated_date = ? AND status = 'open'
        ORDER BY severity, rule_fired
        """,
        (today,),
    ).fetchall()


def awaiting_user(conn):
    """Three buckets that need YOU to act."""
    briefs_to_approve = conn.execute(
        "SELECT id, title, pillar, brief_path FROM articles "
        "WHERE status = 'brief' AND brief_path IS NOT NULL ORDER BY id"
    ).fetchall()
    drafts_for_derm = conn.execute(
        "SELECT id, title, pillar, reviewer, draft_path FROM articles "
        "WHERE status = 'draft' AND draft_path IS NOT NULL ORDER BY id"
    ).fetchall()
    gmail_drafts = conn.execute(
        "SELECT id, target_site, contact, gmail_draft_id FROM backlinks "
        "WHERE gmail_draft_id IS NOT NULL AND status IN ('Prospect') ORDER BY id"
    ).fetchall()
    candidates = conn.execute(
        "SELECT id, keyword FROM keywords WHERE status = 'candidate' ORDER BY id"
    ).fetchall()
    return briefs_to_approve, drafts_for_derm, gmail_drafts, candidates


def in_derm_review(conn):
    return conn.execute(
        "SELECT title, pillar, reviewer, updated_at FROM articles "
        "WHERE status = 'in_review' ORDER BY updated_at"
    ).fetchall()


def rank_movers(conn, days: int = 7, limit: int = 10):
    """Biggest position changes over the last N days."""
    return conn.execute(
        """
        WITH recent AS (
          SELECT keyword_id, target_url, position, snapshot_date,
                 ROW_NUMBER() OVER (PARTITION BY keyword_id, target_url
                                    ORDER BY snapshot_date DESC) AS rn
          FROM rank_snapshots
          WHERE snapshot_date >= date('now', ?)
        )
        SELECT k.keyword,
               MIN(CASE WHEN r.rn = (SELECT MAX(rn) FROM recent
                                     WHERE keyword_id = r.keyword_id
                                       AND target_url = r.target_url)
                        THEN r.position END) AS old_pos,
               MIN(CASE WHEN r.rn = 1 THEN r.position END) AS new_pos,
               r.target_url
        FROM recent r
        JOIN keywords k ON k.id = r.keyword_id
        GROUP BY r.keyword_id, r.target_url
        HAVING old_pos IS NOT NULL AND new_pos IS NOT NULL
           AND ABS(old_pos - new_pos) >= 2
        ORDER BY ABS(old_pos - new_pos) DESC
        LIMIT ?
        """,
        (f"-{days} days", limit),
    ).fetchall()


def headline_counts(conn):
    """Top-3 / Top-10 / Top-20 keyword counts from the latest snapshot per kw."""
    row = conn.execute(
        """
        WITH latest AS (
          SELECT keyword_id, position,
                 ROW_NUMBER() OVER (PARTITION BY keyword_id
                                    ORDER BY snapshot_date DESC) AS rn
          FROM rank_snapshots
        )
        SELECT
          SUM(CASE WHEN position <= 3 THEN 1 ELSE 0 END) AS top3,
          SUM(CASE WHEN position <= 10 THEN 1 ELSE 0 END) AS top10,
          SUM(CASE WHEN position <= 20 THEN 1 ELSE 0 END) AS top20,
          COUNT(*) AS tracked,
          AVG(position) AS avg_position
        FROM latest WHERE rn = 1
        """
    ).fetchone()
    return {
        "top3": row["top3"] or 0,
        "top10": row["top10"] or 0,
        "top20": row["top20"] or 0,
        "tracked": row["tracked"] or 0,
        "avg_position": row["avg_position"],
    }


def article_pipeline(conn):
    rows = conn.execute(
        "SELECT status, COUNT(*) AS n FROM articles GROUP BY status"
    ).fetchall()
    return {r["status"]: r["n"] for r in rows}


def backlink_pipeline(conn):
    rows = conn.execute(
        "SELECT status, COUNT(*) AS n FROM backlinks GROUP BY status"
    ).fetchall()
    return {r["status"]: r["n"] for r in rows}


# ─────────────────────────────────────────────────────────────
# markdown formatters
# ─────────────────────────────────────────────────────────────
def fmt_movers(rows) -> str:
    if not rows:
        return "_no rank movers in the last 7 days (or no snapshot history yet — GSC ingest not connected)._"
    out = []
    for r in rows:
        delta = r["old_pos"] - r["new_pos"]  # positive = improving
        arrow = "🔼" if delta > 0 else "🔽"
        out.append(
            f"- {arrow} **{r['keyword']}** — {r['old_pos']:.0f} → {r['new_pos']:.0f} "
            f"({'+' if delta > 0 else ''}{delta:.0f})  ·  `{r['target_url']}`"
        )
    return "\n".join(out)


def fmt_queue(rows) -> str:
    if not rows:
        return "_no active keywords on the queue._"
    out = []
    for r in rows:
        score = f"{r['opportunity_score']:.2f}" if r["opportunity_score"] is not None else "—"
        vfd = " _(unverified vol/diff)_" if r["unverified"] else ""
        out.append(f"- **{score}** · _{r['priority'] or '-'}_ · `{r['pillar']}` — {r['keyword']}{vfd}")
    return "\n".join(out)


def fmt_actions(rows) -> str:
    if not rows:
        return "_no §8 actions opened today — engine had nothing to fire on (likely no rank history yet)._"
    sev_label = {1: "🔴 act today", 2: "🟡 medium", 3: "🟢 low"}
    out = []
    for r in rows:
        out.append(
            f"### `{r['rule_fired']}` · {sev_label.get(r['severity'], '')}\n"
            f"**Target:** {r['target_description']}\n\n"
            f"{r['description']}\n"
        )
    return "\n".join(out)


def fmt_awaiting(briefs, drafts, gmails, candidates) -> str:
    parts = []
    if briefs:
        parts.append("**Briefs to approve** (so I can draft the articles):")
        for b in briefs:
            parts.append(f"- `[{b['pillar']}]` {b['title']}  ·  `{b['brief_path']}`")
    if drafts:
        parts.append("\n**Drafts to route to your reviewer** ("
                     f"Jennifer Conrad, MD or Sarah Lumen, CT):")
        for d in drafts:
            parts.append(f"- `[{d['pillar']}]` {d['title']}  · reviewer: {d['reviewer']}  ·  `{d['draft_path']}`")
    if gmails:
        parts.append("\n**Gmail drafts to review + send:**")
        for g in gmails:
            parts.append(f"- {g['target_site']}  · contact: {g['contact']}  · draft: `{g['gmail_draft_id']}`")
    if candidates:
        parts.append("\n**New GSC candidate keywords needing a decision** (target or skip):")
        for c in candidates:
            parts.append(f"- {c['keyword']}  ·  https://search.google.com/search?q={c['keyword'].replace(' ', '+')}")
    if not parts:
        return "_nothing awaiting you right now._"
    return "\n".join(parts)


def fmt_pipeline(articles: dict, backlinks: dict) -> str:
    total_articles = sum(articles.values())
    total_backlinks = sum(backlinks.values())
    art_line = "  ·  ".join(
        f"**{k}**: {v}" for k, v in sorted(articles.items())
    ) or "_no articles_"
    bl_line = "  ·  ".join(
        f"**{k}**: {v}" for k, v in sorted(backlinks.items())
    ) or "_no backlinks tracked_"
    return f"- Articles (total {total_articles}) — {art_line}\n- Backlinks (total {total_backlinks}) — {bl_line}"


# ─────────────────────────────────────────────────────────────
# main
# ─────────────────────────────────────────────────────────────
def build_report(conn, run_date: date, run_summary: dict | None = None) -> str:
    iso = run_date.isoformat()
    counts = headline_counts(conn)
    avg_pos = f"{counts['avg_position']:.1f}" if counts["avg_position"] is not None else "—"

    summary_block = ""
    if run_summary:
        parts = []
        for k, v in run_summary.items():
            parts.append(f"- {k}: {v}")
        summary_block = "\n".join(parts)
    else:
        summary_block = "_loop did not run a full ingest cycle (manual report build)._"

    md = f"""# Fleur SEO — Daily Report — {iso}

Generated {datetime.now().isoformat(timespec='seconds')}

---

## What the loop did today

{summary_block}

---

## Awaiting your decision

{fmt_awaiting(*awaiting_user(conn))}

---

## In medical review

"""
    derm = in_derm_review(conn)
    if derm:
        for d in derm:
            md += f"- _{d['title']}_  · reviewer: {d['reviewer']}  · since: {d['updated_at']}\n"
    else:
        md += "_nothing currently in medical review._\n"

    md += f"""
---

## Rank movers — last 7 days

{fmt_movers(rank_movers(conn))}

---

## §8 actions opened today

{fmt_actions(actions_today(conn, iso))}

---

## Headline numbers

- **Tracked keywords:** {counts['tracked']}  ·  **Top 3:** {counts['top3']}  ·  **Top 10:** {counts['top10']}  ·  **Top 20:** {counts['top20']}  ·  **Avg position:** {avg_pos}

### Pipeline
{fmt_pipeline(article_pipeline(conn), backlink_pipeline(conn))}

---

## Top of the keyword queue (re-scored)

{fmt_queue(queue_head(conn, 5))}

---

_Fleur SEO operating engine — playbook §2 daily loop. Strategy doc: `seo-playbook.docx`._
"""
    return md


def write_report(run_date: date, run_summary: dict | None = None) -> Path:
    REPORTS_DIR.mkdir(parents=True, exist_ok=True)
    out = REPORTS_DIR / f"{run_date.isoformat()}-daily.md"

    conn = connect()
    try:
        md = build_report(conn, run_date, run_summary)
    finally:
        conn.close()

    out.write_text(md)
    return out


def main() -> int:
    p = argparse.ArgumentParser()
    p.add_argument("--date", default=date.today().isoformat())
    args = p.parse_args()
    run_date = datetime.fromisoformat(args.date).date()
    path = write_report(run_date)
    print(f"wrote {path}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
