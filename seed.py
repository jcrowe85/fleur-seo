"""Seed the database from seo-worksheet.xlsx.

What gets imported:
  - Keyword Map → keywords (volume/difficulty marked unverified=1, since the
    sample workbook came from claude.ai web and used hallucinated numbers).
  - Content Calendar → articles (with reviewers normalized to real names from .env).

What does NOT get imported:
  - Rank Tracker positions (also hallucinated — real history starts from GSC).
  - Backlink Tracker rows (these are sample only; real prospects added later).

Usage:
    python3 seed.py [--force]    # --force wipes existing rows first
"""
from __future__ import annotations

import argparse
import os
import sys
from pathlib import Path

from dotenv import load_dotenv
from openpyxl import load_workbook

from db import connect

BASE = Path(__file__).parent.resolve()
load_dotenv(BASE / ".env")
WORKSHEET = BASE / "seo-worksheet.xlsx"

# Map the playbook's display pillar names → DB enum values
PILLAR_MAP = {
    "Postpartum": "postpartum",
    "Copper Peptides": "copper_peptides",
    "Menopause": "menopause",
    "Routine & Tools": "routine",
}

# Map worksheet status strings → DB enum values
STATUS_MAP = {
    "Brief": "brief",
    "Draft": "draft",
    "Published": "published",
    "In Review": "in_review",
}

# Normalize the worksheet's vague reviewer strings → real names from .env
DERM_NAME = os.environ.get("REVIEWER_DERM_NAME", "Jennifer Conrad, MD")
TRICH_NAME = os.environ.get("REVIEWER_TRICH_NAME", "Sarah Lumen, CT")


def normalize_reviewer(raw: str | None, pillar: str) -> str | None:
    """Worksheet uses 'Dr. (board-cert derm)' / 'Dr. review' / 'internal'.
    Real names live in .env. Map health pillars → derm; routine → trichologist
    or internal depending on the source string."""
    if not raw:
        return None
    r = raw.strip().lower()
    if "internal" in r:
        return None  # no medical reviewer needed
    if "derm" in r:
        return DERM_NAME
    # Routine/how-to content: trichologist review is appropriate
    if pillar == "routine":
        return TRICH_NAME
    # default for health pillars: derm
    return DERM_NAME


def seed_keywords(conn, force: bool) -> int:
    wb = load_workbook(WORKSHEET, data_only=True)
    ws = wb["1 · Keyword Map"]

    if force:
        conn.execute("DELETE FROM keywords")

    inserted = 0
    # Row 4 is the header; data starts at row 5
    for row in ws.iter_rows(min_row=5, values_only=True):
        # # | Keyword | Pillar | Volume | Difficulty | Intent | BusinessFit | Position | Boost | Score | Priority | Notes
        if not row or not row[1]:
            continue
        idx, keyword, pillar_raw, volume, difficulty, intent, biz_fit, position, boost, score, priority, notes = row[:12]
        pillar = PILLAR_MAP.get((pillar_raw or "").strip())
        if not pillar:
            print(f"  skip   row {idx}: unknown pillar '{pillar_raw}'", file=sys.stderr)
            continue

        try:
            conn.execute(
                """
                INSERT INTO keywords
                    (keyword, pillar, intent, business_fit, search_volume,
                     difficulty, position_boost, opportunity_score, priority,
                     serp_notes, unverified, status)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, 1, 'active')
                """,
                (
                    keyword.strip(),
                    pillar,
                    int(intent) if intent is not None else None,
                    int(biz_fit) if biz_fit is not None else None,
                    int(volume) if volume is not None else None,
                    int(difficulty) if difficulty is not None else None,
                    float(boost) if boost is not None else 1.0,
                    float(score) if score is not None else None,
                    priority,
                    notes,
                ),
            )
            inserted += 1
        except Exception as e:
            print(f"  fail   '{keyword}': {e}", file=sys.stderr)

    return inserted


def seed_articles(conn, force: bool) -> int:
    wb = load_workbook(WORKSHEET, data_only=True)
    ws = wb["2 · Content Calendar"]

    if force:
        conn.execute("DELETE FROM articles")

    inserted = 0
    for row in ws.iter_rows(min_row=5, values_only=True):
        # # | Target keyword/title | Pillar | Type | Hub or Spoke | Internal links | Author | Reviewer | Status | Publish date | URL | CTA
        if not row or not row[1]:
            continue
        idx, title, pillar_raw, type_, hub_spoke, internal_links, author, reviewer_raw, status_raw, publish_date, url, cta = row[:12]
        pillar = PILLAR_MAP.get((pillar_raw or "").strip())
        if not pillar:
            print(f"  skip   article '{title}': unknown pillar '{pillar_raw}'", file=sys.stderr)
            continue

        # Try to link to an existing keyword (the title is often the keyword)
        kw_row = conn.execute(
            "SELECT id FROM keywords WHERE LOWER(keyword) = LOWER(?)",
            (title.strip(),),
        ).fetchone()
        keyword_id = kw_row["id"] if kw_row else None

        status = STATUS_MAP.get((status_raw or "").strip(), "queued")
        reviewer = normalize_reviewer(reviewer_raw, pillar)

        # Publish date can be datetime or string
        pd = publish_date.date().isoformat() if hasattr(publish_date, "date") else publish_date

        conn.execute(
            """
            INSERT INTO articles
                (title, target_keyword_id, pillar, type, hub_or_spoke,
                 internal_links_to, author, reviewer, status, publish_date,
                 url, cta_tieback)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (title.strip(), keyword_id, pillar, type_, hub_spoke,
             internal_links, author, reviewer, status, pd, url, cta),
        )
        inserted += 1

    return inserted


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--force", action="store_true",
                        help="Wipe existing keywords/articles before seeding")
    args = parser.parse_args()

    if not WORKSHEET.exists():
        print(f"missing {WORKSHEET}", file=sys.stderr)
        return 1

    conn = connect()
    try:
        kw_count = seed_keywords(conn, args.force)
        art_count = seed_articles(conn, args.force)
        conn.commit()
    finally:
        conn.close()

    print(f"seeded {kw_count} keywords, {art_count} articles from {WORKSHEET.name}")
    print("note: keyword volumes/difficulties marked unverified=1 (placeholder from claude.ai web)")
    print("      no rank snapshots imported — real history starts from GSC ingest")
    return 0


if __name__ == "__main__":
    sys.exit(main())
