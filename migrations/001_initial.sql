-- Fleur SEO Operating System — initial schema
-- Matches the playbook §2 loop and the worksheet tab structure.

PRAGMA foreign_keys = ON;

-- ─────────────────────────────────────────────────────────────
-- keywords: the keyword map (worksheet tab "1 · Keyword Map")
-- ─────────────────────────────────────────────────────────────
CREATE TABLE IF NOT EXISTS keywords (
    id                  INTEGER PRIMARY KEY AUTOINCREMENT,
    keyword             TEXT    NOT NULL UNIQUE,
    pillar              TEXT    NOT NULL CHECK(pillar IN
                            ('copper_peptides', 'postpartum', 'menopause', 'routine')),
    intent              INTEGER CHECK(intent BETWEEN 1 AND 3),
    business_fit        INTEGER CHECK(business_fit BETWEEN 1 AND 5),
    search_volume       INTEGER,
    difficulty          INTEGER CHECK(difficulty BETWEEN 0 AND 100),
    position_boost      REAL    DEFAULT 1.0,
    opportunity_score   REAL,
    priority            TEXT,    -- 'high', 'medium', 'watch'
    serp_notes          TEXT,
    status              TEXT    NOT NULL DEFAULT 'active'
                            CHECK(status IN ('active', 'candidate', 'retired')),
    unverified          INTEGER NOT NULL DEFAULT 0,  -- 1 if volume/difficulty are placeholder (no API verification)
    created_at          TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
    updated_at          TIMESTAMP DEFAULT CURRENT_TIMESTAMP
);

CREATE INDEX IF NOT EXISTS idx_keywords_pillar ON keywords(pillar);
CREATE INDEX IF NOT EXISTS idx_keywords_status ON keywords(status);
CREATE INDEX IF NOT EXISTS idx_keywords_priority ON keywords(priority);

-- ─────────────────────────────────────────────────────────────
-- rank_snapshots: time-series of GSC positions per keyword/url/day
-- ─────────────────────────────────────────────────────────────
CREATE TABLE IF NOT EXISTS rank_snapshots (
    id              INTEGER PRIMARY KEY AUTOINCREMENT,
    keyword_id      INTEGER NOT NULL REFERENCES keywords(id) ON DELETE CASCADE,
    target_url      TEXT    NOT NULL,    -- the URL that ranked for the query on this date
    snapshot_date   DATE    NOT NULL,
    position        REAL,                -- avg position (GSC reports decimals)
    impressions     INTEGER NOT NULL DEFAULT 0,
    clicks          INTEGER NOT NULL DEFAULT 0,
    ctr             REAL,                -- clicks / impressions
    source          TEXT    NOT NULL DEFAULT 'gsc'
                        CHECK(source IN ('gsc', 'dataforseo', 'manual')),
    created_at      TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
    UNIQUE(keyword_id, target_url, snapshot_date, source)
);

CREATE INDEX IF NOT EXISTS idx_snap_date ON rank_snapshots(snapshot_date);
CREATE INDEX IF NOT EXISTS idx_snap_keyword_date ON rank_snapshots(keyword_id, snapshot_date);

-- ─────────────────────────────────────────────────────────────
-- articles: the content calendar (worksheet tab "2 · Content Calendar")
-- ─────────────────────────────────────────────────────────────
CREATE TABLE IF NOT EXISTS articles (
    id                  INTEGER PRIMARY KEY AUTOINCREMENT,
    title               TEXT    NOT NULL,
    target_keyword_id   INTEGER REFERENCES keywords(id) ON DELETE SET NULL,
    pillar              TEXT    NOT NULL CHECK(pillar IN
                            ('copper_peptides', 'postpartum', 'menopause', 'routine')),
    type                TEXT,                            -- 'Pillar hub', 'Listicle/Buyer', 'Comparison', etc.
    hub_or_spoke        TEXT    CHECK(hub_or_spoke IN ('Hub', 'Spoke')),
    internal_links_to   TEXT,                            -- free-form, e.g. "postpartum hub; product"
    cta_tieback         TEXT,
    author              TEXT,                            -- usually 'J. Crowe' or 'freelancer'
    reviewer            TEXT,                            -- 'Jennifer Conrad, MD' or 'Sarah Lumen, CT' (or both)
    status              TEXT    NOT NULL DEFAULT 'queued'
                            CHECK(status IN ('queued', 'brief', 'draft', 'in_review', 'approved', 'published', 'paused')),
    brief_path          TEXT,                            -- briefs/YYYY-MM/slug.md
    draft_path          TEXT,                            -- drafts/YYYY-MM/slug.md
    publish_date        DATE,
    url                 TEXT,                            -- final URL after publish
    shopify_article_id  TEXT,                            -- Shopify CMS id after publish via MCP
    approved_at         TIMESTAMP,
    approved_by         TEXT,                            -- e.g. 'Jennifer Conrad, MD'
    created_at          TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
    updated_at          TIMESTAMP DEFAULT CURRENT_TIMESTAMP
);

CREATE INDEX IF NOT EXISTS idx_articles_status ON articles(status);
CREATE INDEX IF NOT EXISTS idx_articles_pillar ON articles(pillar);
CREATE INDEX IF NOT EXISTS idx_articles_kw ON articles(target_keyword_id);

-- ─────────────────────────────────────────────────────────────
-- backlinks: outreach pipeline (worksheet tab "4 · Backlink Tracker")
-- ─────────────────────────────────────────────────────────────
CREATE TABLE IF NOT EXISTS backlinks (
    id                  INTEGER PRIMARY KEY AUTOINCREMENT,
    target_site         TEXT    NOT NULL,                -- 'Healthline (postpartum products round-up)'
    channel             TEXT,                            -- 'Round-up inclusion', 'Digital PR / expert quote', etc.
    domain_authority    INTEGER,
    target_url_ours     TEXT,                            -- the page we want linked
    anchor_type         TEXT,                            -- 'brand', 'descriptive', 'editorial', 'brand/descriptive'
    contact             TEXT,                            -- 'editor', 'journalist@xyz.com', etc.
    status              TEXT    NOT NULL DEFAULT 'Prospect'
                            CHECK(status IN ('Prospect', 'Contacted', 'Replied', 'Negotiating', 'Won', 'Lost')),
    last_touch          DATE,
    live_url            TEXT,                            -- once won
    notes               TEXT,
    gmail_draft_id      TEXT,                            -- when outreach drafted via Gmail MCP
    created_at          TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
    updated_at          TIMESTAMP DEFAULT CURRENT_TIMESTAMP
);

CREATE INDEX IF NOT EXISTS idx_backlinks_status ON backlinks(status);

-- ─────────────────────────────────────────────────────────────
-- actions: the daily worklist queue produced by §8 rules
-- ─────────────────────────────────────────────────────────────
CREATE TABLE IF NOT EXISTS actions (
    id                  INTEGER PRIMARY KEY AUTOINCREMENT,
    generated_date      DATE    NOT NULL,
    rule_fired          TEXT    NOT NULL CHECK(rule_fired IN
                            ('WIN_IN_REACH', 'STAGNATION', 'LINK_GAP', 'DROPPING',
                             'CANNIBALIZATION', 'LOW_CTR', 'SCALE_WINNER',
                             'CUT_LOSSES', 'CAPTURE')),
    target_type         TEXT    CHECK(target_type IN ('keyword', 'article', 'url')),
    target_id           INTEGER,                         -- references keywords.id or articles.id depending on target_type
    target_description  TEXT,                            -- human-readable label
    severity            INTEGER NOT NULL DEFAULT 2
                            CHECK(severity BETWEEN 1 AND 3),  -- 1=high (act today), 2=med, 3=low
    description         TEXT    NOT NULL,                -- the recommended action
    status              TEXT    NOT NULL DEFAULT 'open'
                            CHECK(status IN ('open', 'in_progress', 'done', 'snoozed')),
    resolved_at         TIMESTAMP,
    resolution_notes    TEXT,
    created_at          TIMESTAMP DEFAULT CURRENT_TIMESTAMP
);

CREATE INDEX IF NOT EXISTS idx_actions_date_status ON actions(generated_date, status);
CREATE INDEX IF NOT EXISTS idx_actions_rule ON actions(rule_fired);
CREATE INDEX IF NOT EXISTS idx_actions_target ON actions(target_type, target_id);

-- Prevent duplicate open actions for the same rule + target on the same day
CREATE UNIQUE INDEX IF NOT EXISTS uniq_actions_daily
    ON actions(generated_date, rule_fired, target_type, target_id);

-- ─────────────────────────────────────────────────────────────
-- runs: observability for each cron / manual invocation
-- ─────────────────────────────────────────────────────────────
CREATE TABLE IF NOT EXISTS runs (
    id              INTEGER PRIMARY KEY AUTOINCREMENT,
    run_type        TEXT    NOT NULL CHECK(run_type IN ('daily', 'weekly', 'manual')),
    started_at      TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
    completed_at    TIMESTAMP,
    summary         TEXT,                                -- JSON: {actions_opened, articles_touched, etc.}
    error           TEXT,
    report_path     TEXT                                 -- reports/YYYY-MM-DD-daily.md
);

CREATE INDEX IF NOT EXISTS idx_runs_started ON runs(started_at);

-- ─────────────────────────────────────────────────────────────
-- schema_version: simple migration tracking
-- ─────────────────────────────────────────────────────────────
CREATE TABLE IF NOT EXISTS schema_version (
    version     INTEGER PRIMARY KEY,
    applied_at  TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
    name        TEXT
);
