import json
import secrets
import sqlite3
from contextlib import contextmanager
from datetime import datetime, timezone
from pathlib import Path

from app.config import settings


def now_iso() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds").replace("+00:00", "Z")


def get_db_path() -> Path:
    path = settings.db
    path.parent.mkdir(parents=True, exist_ok=True)
    return path


def connect() -> sqlite3.Connection:
    conn = sqlite3.connect(get_db_path(), timeout=30)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA journal_mode=WAL")
    conn.execute("PRAGMA foreign_keys=ON")
    conn.execute("PRAGMA busy_timeout=30000")
    return conn


@contextmanager
def db():
    conn = connect()
    try:
        yield conn
        conn.commit()
    except Exception:
        conn.rollback()
        raise
    finally:
        conn.close()


SCHEMA = """
CREATE TABLE IF NOT EXISTS jobs (
    job_id INTEGER PRIMARY KEY,
    title TEXT,
    title_id INTEGER,
    company_id INTEGER,
    company_name TEXT,
    company_slug TEXT,
    company_logo_url TEXT,
    location TEXT,
    city TEXT,
    region TEXT,
    country_code TEXT,
    geo_id TEXT,
    workplace_type TEXT,
    seniority TEXT,
    employment_type TEXT,
    job_functions TEXT,
    industries TEXT,
    industry_ids TEXT,
    posted_at TEXT,
    posted_at_exact TEXT,
    posted_at_precision TEXT,
    description TEXT,
    description_html TEXT,
    salary_raw TEXT,
    salary_min REAL,
    salary_max REAL,
    salary_currency TEXT,
    salary_period TEXT,
    salary_annual_usd_min REAL,
    salary_annual_usd_max REAL,
    salary_source TEXT,
    applicant_count INTEGER,
    applicant_count_capped INTEGER,
    applicant_count_early INTEGER,
    easy_apply INTEGER,
    offsite_apply INTEGER,
    detail_status TEXT,
    source TEXT,
    first_seen_at TEXT,
    last_seen_at TEXT,
    closed_at TEXT,
    skills TEXT,
    dedupe_hash TEXT,
    repost_of INTEGER,
    quality_score REAL,
    detail_fetched_at TEXT,
    fetched_at TEXT
);

CREATE INDEX IF NOT EXISTS idx_jobs_posted ON jobs(posted_at);
CREATE INDEX IF NOT EXISTS idx_jobs_company ON jobs(company_slug);
CREATE INDEX IF NOT EXISTS idx_jobs_country ON jobs(country_code);
CREATE INDEX IF NOT EXISTS idx_jobs_seniority ON jobs(seniority);
CREATE INDEX IF NOT EXISTS idx_jobs_closed ON jobs(closed_at);
CREATE INDEX IF NOT EXISTS idx_jobs_dedupe ON jobs(dedupe_hash);
CREATE INDEX IF NOT EXISTS idx_jobs_detail ON jobs(detail_status);

CREATE TABLE IF NOT EXISTS job_events (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    job_id INTEGER NOT NULL,
    event TEXT NOT NULL,
    changed_json TEXT,
    observed_at TEXT NOT NULL
);

CREATE INDEX IF NOT EXISTS idx_job_events_job ON job_events(job_id, id);
CREATE INDEX IF NOT EXISTS idx_job_events_time ON job_events(observed_at);

CREATE TABLE IF NOT EXISTS job_provenance (
    job_id INTEGER PRIMARY KEY REFERENCES jobs(job_id) ON DELETE CASCADE,
    source_endpoint TEXT,
    source_kind TEXT,
    extraction_method TEXT,
    detail_source TEXT,
    detail_endpoint TEXT,
    detail_extraction_method TEXT,
    confidence REAL,
    first_observed_at TEXT NOT NULL,
    last_observed_at TEXT NOT NULL,
    detail_observed_at TEXT,
    updated_at TEXT NOT NULL
);

CREATE INDEX IF NOT EXISTS idx_job_provenance_kind ON job_provenance(source_kind);

CREATE TABLE IF NOT EXISTS deletion_audit (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    action TEXT NOT NULL,
    actor TEXT,
    date_from TEXT,
    date_to TEXT,
    counts_json TEXT,
    files_json TEXT,
    details_json TEXT,
    created_at TEXT NOT NULL
);

CREATE INDEX IF NOT EXISTS idx_deletion_audit_created ON deletion_audit(created_at, id);

CREATE VIRTUAL TABLE IF NOT EXISTS jobs_fts USING fts5(
    title,
    company_name,
    location,
    description,
    content='jobs',
    content_rowid='job_id',
    tokenize='unicode61 remove_diacritics 2'
);

CREATE TRIGGER IF NOT EXISTS jobs_ai AFTER INSERT ON jobs BEGIN
    INSERT INTO jobs_fts(rowid, title, company_name, location, description)
    VALUES (new.job_id, new.title, new.company_name, new.location, new.description);
END;

CREATE TRIGGER IF NOT EXISTS jobs_ad AFTER DELETE ON jobs BEGIN
    INSERT INTO jobs_fts(jobs_fts, rowid, title, company_name, location, description)
    VALUES ('delete', old.job_id, old.title, old.company_name, old.location, old.description);
END;

CREATE TRIGGER IF NOT EXISTS jobs_au AFTER UPDATE ON jobs BEGIN
    INSERT INTO jobs_fts(jobs_fts, rowid, title, company_name, location, description)
    VALUES ('delete', old.job_id, old.title, old.company_name, old.location, old.description);
    INSERT INTO jobs_fts(rowid, title, company_name, location, description)
    VALUES (new.job_id, new.title, new.company_name, new.location, new.description);
END;

CREATE TABLE IF NOT EXISTS companies (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    company_id INTEGER UNIQUE,
    slug TEXT UNIQUE,
    name TEXT,
    logo_url TEXT,
    industry TEXT,
    size_min INTEGER,
    size_max INTEGER,
    member_count INTEGER,
    hq TEXT,
    website TEXT,
    jobs_last_30_days INTEGER,
    linkedin_url TEXT,
    description TEXT,
    followers INTEGER,
    profile_fetched_at TEXT,
    first_seen_at TEXT,
    last_seen_at TEXT
);

CREATE INDEX IF NOT EXISTS idx_companies_name ON companies(name);

CREATE TABLE IF NOT EXISTS watchlists (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    name TEXT NOT NULL,
    keywords TEXT NOT NULL,
    location TEXT,
    geo_id TEXT,
    filters_json TEXT,
    active INTEGER NOT NULL DEFAULT 1,
    created_at TEXT NOT NULL,
    last_run_at TEXT
);

CREATE TABLE IF NOT EXISTS collector_state (
    key TEXT PRIMARY KEY,
    value TEXT
);

CREATE TABLE IF NOT EXISTS collector_runs (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    watchlist_id INTEGER,
    started_at TEXT,
    finished_at TEXT,
    pages INTEGER DEFAULT 0,
    cards INTEGER DEFAULT 0,
    new_jobs INTEGER DEFAULT 0,
    updated_jobs INTEGER DEFAULT 0,
    detail_ok INTEGER DEFAULT 0,
    detail_closed INTEGER DEFAULT 0,
    status_2xx INTEGER DEFAULT 0,
    status_429 INTEGER DEFAULT 0,
    status_999 INTEGER DEFAULT 0,
    status_403 INTEGER DEFAULT 0,
    errors TEXT
);

CREATE TABLE IF NOT EXISTS lead_lists (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    name TEXT UNIQUE NOT NULL,
    created_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS leads (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    lead_type TEXT NOT NULL DEFAULT 'job',
    job_id INTEGER,
    target_id TEXT,
    list_id INTEGER,
    note TEXT,
    title TEXT,
    subtitle TEXT,
    url TEXT,
    data_json TEXT,
    created_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS api_keys (
    key TEXT PRIMARY KEY,
    key_id TEXT,
    name TEXT,
    credits INTEGER NOT NULL DEFAULT 1000000,
    created_at TEXT NOT NULL,
    disabled_at TEXT,
    last_used_at TEXT,
    expires_at TEXT,
    scopes TEXT,
    rate_limit_per_minute INTEGER,
    daily_credit_limit INTEGER,
    monthly_credit_limit INTEGER,
    audience TEXT
);

CREATE TABLE IF NOT EXISTS api_rate_events (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    key TEXT NOT NULL,
    ts REAL NOT NULL
);

CREATE INDEX IF NOT EXISTS idx_api_rate_events_key_ts ON api_rate_events(key, ts);

CREATE TABLE IF NOT EXISTS quality_daily (
    day TEXT PRIMARY KEY,
    total_jobs INTEGER,
    new_jobs INTEGER,
    closed_jobs INTEGER,
    fill_json TEXT,
    updated_at TEXT
);

CREATE TABLE IF NOT EXISTS credit_events (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    key TEXT NOT NULL,
    op TEXT NOT NULL,
    cost INTEGER NOT NULL,
    balance_after INTEGER NOT NULL,
    created_at TEXT NOT NULL
);

CREATE INDEX IF NOT EXISTS idx_credit_events_key ON credit_events(key, id);

CREATE TABLE IF NOT EXISTS webhook_endpoints (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    url TEXT NOT NULL,
    secret TEXT NOT NULL,
    events TEXT NOT NULL DEFAULT '*',
    description TEXT,
    active INTEGER NOT NULL DEFAULT 1,
    created_at TEXT NOT NULL,
    last_success_at TEXT,
    last_failure_at TEXT,
    secret_version INTEGER NOT NULL DEFAULT 1,
    previous_secret TEXT,
    previous_secret_version INTEGER,
    previous_secret_expires_at TEXT
);

CREATE TABLE IF NOT EXISTS webhook_deliveries (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    endpoint_id INTEGER NOT NULL,
    event TEXT NOT NULL,
    payload_json TEXT NOT NULL,
    status_code INTEGER,
    error TEXT,
    attempts INTEGER NOT NULL DEFAULT 0,
    created_at TEXT NOT NULL,
    delivered_at TEXT,
    event_id TEXT,
    idempotency_key TEXT,
    error_type TEXT,
    error_retryable INTEGER,
    response_bytes INTEGER,
    replayed_at TEXT,
    last_attempt_at TEXT
);

CREATE INDEX IF NOT EXISTS idx_webhook_deliveries_endpoint
ON webhook_deliveries(endpoint_id, id);

CREATE TABLE IF NOT EXISTS webhook_outbox (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    outbox_key TEXT NOT NULL UNIQUE,
    event_id TEXT NOT NULL UNIQUE,
    event TEXT NOT NULL,
    payload_json TEXT NOT NULL,
    created_at TEXT NOT NULL,
    processed_at TEXT,
    status TEXT NOT NULL DEFAULT 'pending',
    attempts INTEGER NOT NULL DEFAULT 0,
    last_error TEXT,
    claimed_at TEXT
);

CREATE INDEX IF NOT EXISTS idx_webhook_outbox_pending
ON webhook_outbox(processed_at, id);

CREATE TABLE IF NOT EXISTS accounts (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    account_id TEXT UNIQUE NOT NULL,
    api_key TEXT,
    name TEXT,
    headline TEXT,
    profile_url TEXT,
    status TEXT NOT NULL DEFAULT 'ok',
    simulated INTEGER NOT NULL DEFAULT 1,
    created_at TEXT NOT NULL,
    last_used_at TEXT,
    last_checked_at TEXT
);

CREATE TABLE IF NOT EXISTS account_usage (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    account_id TEXT NOT NULL,
    action TEXT NOT NULL,
    created_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS linkedin_people (
    person_id TEXT PRIMARY KEY,
    name TEXT NOT NULL,
    headline TEXT,
    location TEXT,
    profile_url TEXT,
    company_id INTEGER,
    company_name TEXT,
    about TEXT,
    connection_degree INTEGER DEFAULT 2,
    created_at TEXT
);

CREATE TABLE IF NOT EXISTS linkedin_companies (
    company_id INTEGER PRIMARY KEY,
    name TEXT,
    slug TEXT,
    linkedin_url TEXT,
    logo_url TEXT,
    industry TEXT,
    size_min INTEGER,
    size_max INTEGER,
    member_count INTEGER,
    hq_city TEXT,
    hq_country TEXT,
    website TEXT,
    description TEXT,
    followers INTEGER,
    updated_at TEXT
);

CREATE TABLE IF NOT EXISTS linkedin_company_employees (
    company_id INTEGER NOT NULL,
    person_id TEXT NOT NULL,
    PRIMARY KEY (company_id, person_id)
);

CREATE TABLE IF NOT EXISTS linkedin_posts (
    post_id TEXT PRIMARY KEY,
    company_id INTEGER,
    author_name TEXT,
    author_person_id TEXT,
    author_headline TEXT,
    author_url TEXT,
    text TEXT,
    posted_at TEXT,
    url TEXT,
    likes INTEGER DEFAULT 0,
    comments INTEGER DEFAULT 0,
    created_at TEXT
);

CREATE TABLE IF NOT EXISTS account_connections (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    account_id TEXT NOT NULL,
    person_id TEXT NOT NULL,
    connected_at TEXT NOT NULL,
    UNIQUE(account_id, person_id)
);

CREATE TABLE IF NOT EXISTS account_invitations (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    account_id TEXT NOT NULL,
    person_id TEXT NOT NULL,
    message TEXT,
    direction TEXT NOT NULL DEFAULT 'sent',
    status TEXT NOT NULL DEFAULT 'pending',
    created_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS account_conversations (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    account_id TEXT NOT NULL,
    person_id TEXT NOT NULL,
    created_at TEXT NOT NULL,
    last_message_at TEXT,
    UNIQUE(account_id, person_id)
);

CREATE TABLE IF NOT EXISTS account_messages (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    conversation_id INTEGER NOT NULL,
    account_id TEXT NOT NULL,
    sender TEXT NOT NULL,
    body TEXT NOT NULL,
    created_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS account_saved_jobs (
    account_id TEXT NOT NULL,
    job_id INTEGER NOT NULL,
    saved_at TEXT NOT NULL,
    PRIMARY KEY(account_id, job_id)
);

CREATE TABLE IF NOT EXISTS account_reactions (
    account_id TEXT NOT NULL,
    post_id TEXT NOT NULL,
    reaction TEXT NOT NULL,
    created_at TEXT NOT NULL,
    PRIMARY KEY(account_id, post_id)
);

CREATE TABLE IF NOT EXISTS account_comments (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    account_id TEXT NOT NULL,
    post_id TEXT NOT NULL,
    comment TEXT NOT NULL,
    created_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS company_follows (
    account_id TEXT NOT NULL,
    company_id INTEGER NOT NULL,
    followed_at TEXT NOT NULL,
    PRIMARY KEY(account_id, company_id)
);
"""


JOB_COLUMN_MIGRATIONS = {
    "posted_at_precision": "TEXT",
    "fetched_at": "TEXT",
}


def _migrate_jobs(conn: sqlite3.Connection) -> None:
    existing = {row["name"] for row in conn.execute("PRAGMA table_info(jobs)").fetchall()}
    for name, sql_type in JOB_COLUMN_MIGRATIONS.items():
        if name not in existing:
            conn.execute(f"ALTER TABLE jobs ADD COLUMN {name} {sql_type}")
    conn.execute(
        "UPDATE jobs SET posted_at_precision = CASE "
        "WHEN posted_at_exact LIKE '%T%' THEN 'exact' "
        "WHEN posted_at GLOB '[0-9][0-9][0-9][0-9]-[0-9][0-9]-[0-9][0-9]' THEN 'day' "
        "WHEN posted_at GLOB '[0-9][0-9][0-9][0-9]-[0-9][0-9]' THEN 'month' "
        "ELSE posted_at_precision END "
        "WHERE posted_at_precision IS NULL AND posted_at IS NOT NULL"
    )
    conn.execute(
        "UPDATE jobs SET fetched_at = detail_fetched_at "
        "WHERE fetched_at IS NULL AND detail_fetched_at IS NOT NULL"
    )


COMPANY_COLUMN_MIGRATIONS = {
    "linkedin_url": "TEXT",
    "description": "TEXT",
    "followers": "INTEGER",
    "profile_fetched_at": "TEXT",
}

LEADS_SCHEMA = """
CREATE TABLE IF NOT EXISTS leads (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    lead_type TEXT NOT NULL DEFAULT 'job',
    job_id INTEGER,
    target_id TEXT,
    list_id INTEGER,
    note TEXT,
    title TEXT,
    subtitle TEXT,
    url TEXT,
    data_json TEXT,
    created_at TEXT NOT NULL
);
"""


API_KEY_COLUMN_MIGRATIONS = {
    "key_id": "TEXT",
    "disabled_at": "TEXT",
    "last_used_at": "TEXT",
    "expires_at": "TEXT",
    "scopes": "TEXT",
    "rate_limit_per_minute": "INTEGER",
    "daily_credit_limit": "INTEGER",
    "monthly_credit_limit": "INTEGER",
    "audience": "TEXT",
}


def _migrate_api_keys(conn: sqlite3.Connection) -> None:
    key_cols = {row["name"] for row in conn.execute("PRAGMA table_info(api_keys)").fetchall()}
    for name, sql_type in API_KEY_COLUMN_MIGRATIONS.items():
        if name not in key_cols:
            conn.execute(f"ALTER TABLE api_keys ADD COLUMN {name} {sql_type}")
    missing = conn.execute(
        "SELECT key FROM api_keys WHERE key_id IS NULL OR key_id = ''"
    ).fetchall()
    for row in missing:
        conn.execute(
            "UPDATE api_keys SET key_id = ? WHERE key = ?",
            ("key_" + secrets.token_hex(6), row["key"]),
        )
    conn.execute("CREATE UNIQUE INDEX IF NOT EXISTS idx_api_keys_key_id ON api_keys(key_id)")


WEBHOOK_ENDPOINT_COLUMN_MIGRATIONS = {
    "secret_version": "INTEGER NOT NULL DEFAULT 1",
    "previous_secret": "TEXT",
    "previous_secret_version": "INTEGER",
    "previous_secret_expires_at": "TEXT",
}

WEBHOOK_DELIVERY_COLUMN_MIGRATIONS = {
    "event_id": "TEXT",
    "idempotency_key": "TEXT",
    "error_type": "TEXT",
    "error_retryable": "INTEGER",
    "response_bytes": "INTEGER",
    "replayed_at": "TEXT",
    "last_attempt_at": "TEXT",
}


def _migrate_webhooks(conn: sqlite3.Connection) -> None:
    endpoint_cols = {
        row["name"] for row in conn.execute("PRAGMA table_info(webhook_endpoints)").fetchall()
    }
    for name, sql_type in WEBHOOK_ENDPOINT_COLUMN_MIGRATIONS.items():
        if name not in endpoint_cols:
            conn.execute(f"ALTER TABLE webhook_endpoints ADD COLUMN {name} {sql_type}")
    conn.execute(
        "UPDATE webhook_endpoints SET secret_version = 1 "
        "WHERE secret_version IS NULL OR secret_version = 0"
    )
    delivery_cols = {
        row["name"] for row in conn.execute("PRAGMA table_info(webhook_deliveries)").fetchall()
    }
    for name, sql_type in WEBHOOK_DELIVERY_COLUMN_MIGRATIONS.items():
        if name not in delivery_cols:
            conn.execute(f"ALTER TABLE webhook_deliveries ADD COLUMN {name} {sql_type}")
    rows = conn.execute(
        "SELECT id, payload_json FROM webhook_deliveries "
        "WHERE event_id IS NULL OR event_id = '' OR idempotency_key IS NULL OR idempotency_key = ''"
    ).fetchall()
    for row in rows:
        try:
            payload = json.loads(row["payload_json"] or "{}")
        except (TypeError, ValueError):
            payload = {}
        event_id = payload.get("id")
        if event_id:
            conn.execute(
                "UPDATE webhook_deliveries SET event_id = ?, idempotency_key = ? WHERE id = ?",
                (str(event_id), str(event_id), row["id"]),
            )
    conn.execute(
        "CREATE INDEX IF NOT EXISTS idx_webhook_deliveries_event "
        "ON webhook_deliveries(endpoint_id, event_id)"
    )


def _migrate_schema(conn: sqlite3.Connection) -> None:
    _migrate_api_keys(conn)
    _migrate_webhooks(conn)
    provenance_cols = {
        row["name"] for row in conn.execute("PRAGMA table_info(job_provenance)").fetchall()
    }
    if provenance_cols and "detail_observed_at" not in provenance_cols:
        conn.execute("ALTER TABLE job_provenance ADD COLUMN detail_observed_at TEXT")
    company_cols = {row["name"] for row in conn.execute("PRAGMA table_info(companies)").fetchall()}
    for name, sql_type in COMPANY_COLUMN_MIGRATIONS.items():
        if name not in company_cols:
            conn.execute(f"ALTER TABLE companies ADD COLUMN {name} {sql_type}")
    post_cols = {row["name"] for row in conn.execute("PRAGMA table_info(linkedin_posts)").fetchall()}
    if post_cols and "author_person_id" not in post_cols:
        conn.execute("ALTER TABLE linkedin_posts ADD COLUMN author_person_id TEXT")
    invite_cols = {row["name"] for row in conn.execute("PRAGMA table_info(account_invitations)").fetchall()}
    if invite_cols and "direction" not in invite_cols:
        conn.execute("ALTER TABLE account_invitations ADD COLUMN direction TEXT NOT NULL DEFAULT 'sent'")
    lead_cols = {row["name"] for row in conn.execute("PRAGMA table_info(leads)").fetchall()}
    if "lead_type" not in lead_cols:
        conn.execute("ALTER TABLE leads RENAME TO leads_legacy")
        conn.executescript(LEADS_SCHEMA)
        conn.execute(
            "INSERT INTO leads (lead_type, job_id, list_id, note, created_at) "
            "SELECT 'job', job_id, list_id, note, created_at FROM leads_legacy"
        )
        conn.execute("DROP TABLE leads_legacy")


def init_db() -> None:
    with db() as conn:
        conn.executescript(SCHEMA)
        _migrate_jobs(conn)
        _migrate_schema(conn)
        jobs = conn.execute("SELECT COUNT(*) FROM jobs").fetchone()[0]
        indexed = conn.execute("SELECT COUNT(*) FROM jobs_fts").fetchone()[0]
        if jobs and not indexed:
            conn.execute("INSERT INTO jobs_fts(jobs_fts) VALUES ('rebuild')")
    settings.days_dir.mkdir(parents=True, exist_ok=True)
    settings.exports_dir.mkdir(parents=True, exist_ok=True)
