import json
from datetime import datetime, timedelta, timezone

import duckdb

from app.collector.normalize import redact_text
from app.config import settings
from app.db import db
from app.service.canonical import CANONICAL_NAMES, canonical_job, title_id_for
from app.service.export import (
    build_daily_export,
    build_slice,
    dataset_summary,
    sample_payload,
)


def test_canonical_job_maps_schema_values():
    row = {
        "job_id": "4447868457",
        "title": "Senior Data Engineer",
        "company_id": "100401044",
        "company_name": "Acme",
        "company_slug": "acme",
        "location": "Austin, TX",
        "country_code": "US",
        "geo_id": "92000000",
        "employment_type": "Full-time",
        "industries": '["Software"]',
        "industry_ids": "[4]",
        "seniority": "Mid-Senior level",
        "job_functions": '["Engineering"]',
        "posted_at": "2026-12-10",
        "posted_at_exact": "2026-12-10T09:00:00.000Z",
        "first_seen_at": "2026-12-11T00:00:00Z",
        "last_seen_at": "2026-12-12T00:00:00Z",
        "detail_fetched_at": "2026-12-11T01:00:00Z",
        "source": "search",
        "applicant_count": "25",
        "applicant_count_capped": 0,
        "applicant_count_early": 1,
        "closed_at": None,
    }
    out = canonical_job(row)
    assert list(out.keys()) == CANONICAL_NAMES
    assert len(out) == 30
    assert out["job_id"] == 4447868457
    assert out["title_id"] == title_id_for("Senior Data Engineer")
    assert out["description_html"] is None
    assert out["source"] == "search"
    assert out["company_id"] == 100401044
    assert out["geo_id"] == 92000000
    assert out["employment_type"] == "full_time"
    assert out["industries"] == ["Software"]
    assert out["industry_ids"] == [4]
    assert out["seniority"] == "mid_senior"
    assert out["job_functions"] == ["Engineering"]
    assert out["posted_at"] == "2026-12-10T09:00:00.000Z"
    assert out["posted_at_precision"] == "exact"
    assert out["fetched_at"] == "2026-12-11T01:00:00Z"
    assert out["applicant_count"] == 25
    assert out["applicant_count_capped"] is False
    assert out["applicant_count_early"] is True


def test_canonical_title_id_strips_levels():
    assert title_id_for("Senior Data Engineer") == title_id_for("Data Engineer II")


def test_redaction_uses_dataset_tokens():
    text = "Mail a@b.com, call +1 (415) 555-1234, see https://www.linkedin.com/in/jane-doe-123"
    out = redact_text(text)
    assert "[redacted-email]" in out
    assert "[redacted-phone]" in out
    assert "[redacted-profile-url]" in out
    assert "[redacted-profile]" not in out


def test_daily_export_is_first_seen_cohort(fresh_db):
    today = datetime.now(timezone.utc).strftime("%Y-%m-%d")
    old_day = (datetime.now(timezone.utc) - timedelta(days=10)).strftime("%Y-%m-%d")
    with db() as conn:
        conn.execute(
            "INSERT INTO jobs (job_id, title, posted_at, posted_at_exact, source, first_seen_at, last_seen_at, employment_type, seniority) "
            "VALUES (1, 'Engineer', ?, ?, 'linkedin_guest', ?, ?, 'Full-time', 'Mid-Senior level')",
            (old_day, f"{old_day}T10:00:00Z", f"{today}T01:00:00Z", f"{today}T01:00:00Z"),
        )
        conn.execute(
            "INSERT INTO jobs (job_id, title, posted_at, source, first_seen_at, last_seen_at) "
            "VALUES (2, 'Old posting, new sighting', ?, 'search', ?, ?)",
            (old_day, f"{today}T02:00:00Z", f"{today}T02:00:00Z"),
        )
    manifest = build_daily_export(today)
    assert manifest["rows"] == 2
    assert manifest["columns"] == CANONICAL_NAMES
    assert manifest["finalized"] is False
    assert manifest["finalize_at"].startswith((datetime.strptime(today, "%Y-%m-%d") + timedelta(days=3)).strftime("%Y-%m-%d"))
    path = settings.days_dir / f"day={today}" / "jobs.parquet"
    con = duckdb.connect()
    try:
        columns = [row[0] for row in con.execute(f"DESCRIBE SELECT * FROM read_parquet('{path}')").fetchall()]
        row = con.execute(
            f"SELECT employment_type, seniority, posted_at_precision, job_functions FROM read_parquet('{path}') WHERE job_id = 1"
        ).fetchone()
    finally:
        con.close()
    assert [name for name in columns if name != "day"] == CANONICAL_NAMES
    assert row[0] == "full_time"
    assert row[1] == "mid_senior"
    assert row[2] == "exact"
    assert row[3] == []

    old_manifest = build_daily_export(old_day)
    assert old_manifest["rows"] == 0
    assert old_manifest["finalized"] is True


def test_slice_and_sample_payload(fresh_db):
    now = datetime.now(timezone.utc).isoformat(timespec="seconds").replace("+00:00", "Z")
    with db() as conn:
        conn.execute(
            "INSERT INTO jobs (job_id, title, company_name, country_code, industries, first_seen_at, last_seen_at) "
            "VALUES (10, 'Data Engineer', 'Acme', 'US', '[\"Software\"]', ?, ?)",
            (now, now),
        )
        conn.execute(
            "INSERT INTO jobs (job_id, title, company_name, country_code, industries, first_seen_at, last_seen_at) "
            "VALUES (11, 'Nurse', 'Clinic', 'GB', '[\"Healthcare\"]', ?, ?)",
            (now, now),
        )
    out = build_slice(fmt="csv", country="US", role="data")
    assert out["rows"] == 1
    assert out["columns"] == CANONICAL_NAMES
    assert "\n10,Data Engineer," in open(out["path"], encoding="utf-8").read()
    payload = sample_payload(100)
    assert payload["schema"] == "v2 (data.jobs)"
    assert payload["sample_size"] == 2
    assert set(payload["jobs"][0]) == set(CANONICAL_NAMES)
    assert payload["full_dataset"]["total_jobs"] == 2
    assert any("redacted-profile-url" in note for note in payload["notes"])
    summary = dataset_summary()
    assert summary["column_count"] == 30
    assert summary["total_jobs"] == 2
    json.dumps(payload)
