"""Main entrypoint — runs the playbook §2 loop.

    Ingest → Score → Rules → (Produce/Promote — Phase 2) → Report

Logs each run to the `runs` table for observability.

Usage:
    python3 loop.py                    # full daily loop
    python3 loop.py --skip-ingest      # skip GSC pull (useful before creds wired)
    python3 loop.py --type weekly
    python3 loop.py --dry-run          # don't insert §8 actions; just print
"""
from __future__ import annotations

import argparse
import json
import sys
import traceback
from datetime import date, datetime
from pathlib import Path

from db import connect

BASE = Path(__file__).parent.resolve()


def start_run(conn, run_type: str) -> int:
    cur = conn.execute(
        "INSERT INTO runs (run_type, started_at) VALUES (?, CURRENT_TIMESTAMP)",
        (run_type,),
    )
    conn.commit()
    return cur.lastrowid


def finish_run(conn, run_id: int, summary: dict, report_path: str | None,
               error: str | None = None) -> None:
    conn.execute(
        """
        UPDATE runs
        SET completed_at = CURRENT_TIMESTAMP,
            summary = ?,
            report_path = ?,
            error = ?
        WHERE id = ?
        """,
        (json.dumps(summary), report_path, error, run_id),
    )
    conn.commit()


def step_ingest(skip: bool) -> dict:
    if skip:
        return {"step": "ingest", "skipped": True, "reason": "--skip-ingest flag"}
    try:
        import gsc  # noqa: F401  — module only exists once Phase 1.5 lands
        return gsc.ingest_yesterday()
    except ImportError:
        return {"step": "ingest", "skipped": True, "reason": "gsc.py not yet implemented"}
    except FileNotFoundError as e:
        return {"step": "ingest", "skipped": True, "reason": f"missing creds: {e}"}


def step_score() -> dict:
    import score
    conn = connect()
    try:
        n = score.recompute_all(conn)
    finally:
        conn.close()
    return {"step": "score", "keywords_rescored": n}


def step_rules(dry_run: bool) -> dict:
    import rules
    conn = connect()
    try:
        totals = {}
        all_items = []
        for name, fn in rules.RULES:
            items = fn(conn)
            totals[name] = len(items)
            all_items.extend(items)
        if dry_run:
            inserted = 0
        else:
            inserted = rules.insert_actions(conn, all_items)
        conn.commit()
    finally:
        conn.close()
    return {"step": "rules", "actions_opened": inserted, "by_rule": totals}


def step_report(run_summary: dict) -> tuple[Path, dict]:
    import report
    path = report.write_report(date.today(), run_summary)
    return path, {"step": "report", "path": str(path.relative_to(BASE))}


def main() -> int:
    p = argparse.ArgumentParser()
    p.add_argument("--skip-ingest", action="store_true",
                   help="skip GSC ingest (use when creds aren't provisioned yet)")
    p.add_argument("--type", default="daily",
                   choices=["daily", "weekly", "manual"])
    p.add_argument("--dry-run", action="store_true",
                   help="don't write §8 actions to db")
    args = p.parse_args()

    started = datetime.now()
    print(f"\n=== Fleur SEO loop ({args.type}) — {started.isoformat(timespec='seconds')} ===\n")

    conn = connect()
    try:
        run_id = start_run(conn, args.type)
    finally:
        conn.close()

    summary = {}
    error_msg = None
    report_path: Path | None = None

    try:
        # 1. INGEST
        s = step_ingest(args.skip_ingest)
        summary["ingest"] = s
        print(f"  [1/4] ingest:  {s}")

        # 2. SCORE
        s = step_score()
        summary["score"] = s
        print(f"  [2/4] score:   {s}")

        # 3. RULES
        s = step_rules(args.dry_run)
        summary["rules"] = s
        print(f"  [3/4] rules:   {s['actions_opened']} new action(s) opened")

        # 4. REPORT
        report_path, s = step_report(summary)
        summary["report"] = s
        print(f"  [4/4] report:  {s['path']}")

    except Exception:
        error_msg = traceback.format_exc()
        print(f"\nERROR:\n{error_msg}", file=sys.stderr)
        return 1
    finally:
        conn = connect()
        try:
            finish_run(conn, run_id,
                       summary=summary,
                       report_path=str(report_path.relative_to(BASE)) if report_path else None,
                       error=error_msg)
        finally:
            conn.close()

    elapsed = (datetime.now() - started).total_seconds()
    print(f"\ndone in {elapsed:.1f}s.")
    if report_path:
        print(f"read: {report_path}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
