# Fleur SEO Operating Engine

Daily-cron SEO operating system for [tryfleur.com](https://tryfleur.com) based on the May 2026 strategy playbook (`seo-playbook.docx`) and worksheet (`seo-worksheet.xlsx`).

## What it does

Runs the playbook's six-stage loop autonomously each morning:

**Discover → Prioritize → Produce → Promote → Monitor → Iterate**

1. Pulls fresh Google Search Console data into a local SQLite database
2. Re-scores keywords with the Opportunity formula (playbook §4)
3. Runs the §8 decision rules to detect movers, stagnaters, droppers, link gaps
4. Drafts content briefs and articles for top-of-queue keywords
5. Drafts outreach emails to backlink prospects (saved as Gmail drafts for human review)
6. Publishes derm-reviewed articles to the Shopify blog
7. Writes a daily markdown report summarizing what was done and what needs your input

## Quickstart

```bash
# 1. Install dependencies
pip install -r requirements.txt

# 2. Configure credentials
cp .env.example .env
#    then edit .env and follow GSC_SETUP.md to provision the GSC service account

# 3. Initialize the database
python3 migrate.py
python3 seed.py                  # imports the worksheet keywords + content calendar

# 4. Run the loop manually first (skip GSC ingest until creds are ready)
python3 loop.py --skip-ingest

# 5. Read today's report
ls reports/
```

## Repo layout

| File / dir         | What it is                                                                |
|--------------------|---------------------------------------------------------------------------|
| `seo-playbook.docx`| The strategy spec (do not edit)                                           |
| `seo-worksheet.xlsx`| Original schema reference (do not edit)                                  |
| `data/fleur_seo.db`| SQLite source of truth (keywords, ranks, articles, backlinks, actions)    |
| `briefs/`          | Markdown content briefs (one file per article)                            |
| `drafts/`          | Article drafts awaiting medical review                                    |
| `reports/`         | Daily / weekly markdown reports                                           |
| `migrations/`      | SQL migrations applied in order                                           |
| `db.py`            | SQLite connection helpers                                                 |
| `migrate.py`       | Apply migrations                                                          |
| `seed.py`          | Import worksheet into the DB                                              |
| `score.py`         | Opportunity Score (playbook §4)                                           |
| `gsc.py`           | GSC API ingest                                                            |
| `rules.py`         | §8 decision rules                                                         |
| `report.py`        | Daily markdown report generator                                           |
| `loop.py`          | Main entry point — runs the whole loop                                    |

## Operating model

The engine is operated **by Claude on the user's behalf**, not by the user. Each morning Claude (via cron) runs `loop.py`, does the work, and produces a report. The user reviews the report and:

1. Approves briefs Claude generated (so Claude can draft the article)
2. Routes drafts to reviewers — **Jennifer Conrad, MD (Board Certified Dermatologist)** and **Sarah Lumen, Certified Trichologist** — and records their approval
3. Sends Gmail drafts Claude prepared for backlink outreach
4. Provides direction on new keywords / pillar emphasis

See `GSC_SETUP.md` for the one-time Google Search Console credential setup.

## Status

🚧 Phase 1 in progress — scaffold, schema, seed, opportunity score, §8 rules, daily report.
