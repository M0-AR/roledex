import csv
import json
import os
from datetime import datetime, timezone
from pathlib import Path

import duckdb
import pytest
from fastapi.testclient import TestClient

from app.collector.detail import DETAIL_URL
from app.config import settings
from app.db import db
from app.main import create_app
from app.service.canonical import CANONICAL_NAMES
from app.service.export import build_daily_export, build_slice
from app.service.provenance import PROVENANCE_NAMES
from app.service.quality import QUALITY_FIELDS, snapshot_quality
from app.service import retention


@pytest.fixture()
def client(fresh_db):
    with TestClient(create_app()) as test_client:
        yield test_client


def insert_job(conn, job_id: int, day: str, **overrides) -> None:
    stamp = f"{day}T12:00:00Z"
    values = {
        "job_id": job_id,
        "title": "Data Engineer",
        "company_name": "Acme",
        "location": "Austin, TX",
        "posted_at": day,
        "source": "search",
        "detail_status": "card",
        "first_seen_at": stamp,
        "last_seen_at": stamp,
        "skills": "[]",
        "job_functions": "[]",
        "industries": "[]",
        "industry_ids": "[]",
    }
    values.update(overrides)
    cols = ", ".join(values)
    marks = ", ".join("?" for _ in values)
    conn.execute(f"INSERT INTO jobs ({cols}) VALUES ({marks})", list(values.values()))


def insert_provenance(conn, job_id: int, day: str, **overrides) -> None:
    stamp = f"{day}T12:00:00Z"
    values = {
        "job_id": job_id,
        "source_endpoint": "https://www.linkedin.com/jobs-guest/jobs/api/seeMoreJobPostings/search",
        "source_kind": "search",
        "extraction_method": "card_html",
        "detail_source": None,
        "detail_endpoint": None,
        "detail_extraction_method": None,
        "confidence": 0.5,
        "first_observed_at": stamp,
        "last_observed_at": stamp,
        "detail_observed_at": None,
        "updated_at": stamp,
    }
    values.update(overrides)
    cols = ", ".join(values)
    marks = ", ".join("?" for _ in values)
    conn.execute(
        f"INSERT INTO job_provenance ({cols}) VALUES ({marks})",
        list(values.values()),
    )


def insert_endpoint(conn) -> None:
    conn.execute(
        "INSERT INTO webhook_endpoints (id, url, secret, events, created_at) "
        "VALUES (1, 'https://example.test/hook', 'secret', '*', '2026-01-01T00:00:00Z')"
    )


def insert_delivery(conn, job_id: int, created_at: str) -> None:
    payload = {
        "id": "evt_" + str(job_id),
        "event": "job.created",
        "created_at": created_at,
        "data": {"job_id": job_id},
    }
    conn.execute(
        "INSERT INTO webhook_deliveries (endpoint_id, event, payload_json, created_at, status_code) "
        "VALUES (1, 'job.created', ?, ?, 200)",
        (json.dumps(payload), created_at),
    )


def insert_outbox(conn, key: str, job_id: int, created_at: str, processed_at: str | None) -> None:
    payload = {
        "id": "evt_" + key,
        "event": "job.created",
        "created_at": created_at,
        "data": {"job_id": job_id},
    }
    conn.execute(
        "INSERT INTO webhook_outbox "
        "(outbox_key, event_id, event, payload_json, created_at, processed_at, status, attempts) "
        "VALUES (?, ?, 'job.created', ?, ?, ?, ?, 1)",
        (
            key,
            "evt_" + key,
            json.dumps(payload),
            created_at,
            processed_at,
            "processed" if processed_at else "pending",
        ),
    )


def make_day_dir(day: str) -> Path:
    path = settings.days_dir / f"day={day}"
    path.mkdir(parents=True, exist_ok=True)
    (path / "manifest.json").write_text("{}", encoding="utf-8")
    return path


def make_slice(name: str, day: str) -> Path:
    settings.exports_dir.mkdir(parents=True, exist_ok=True)
    path = settings.exports_dir / name
    path.write_text("x", encoding="utf-8")
    ts = datetime.fromisoformat(f"{day}T12:00:00+00:00").timestamp()
    os.utime(path, (ts, ts))
    return path


def test_provenance_in_job_detail_and_optional_export(client, fresh_db):
    day = "2026-02-10"
    stamp = f"{day}T12:00:00Z"
    with db() as conn:
        insert_job(
            conn,
            6001,
            day,
            detail_status="full",
            detail_fetched_at=stamp,
            description="Python role",
        )
        insert_provenance(
            conn,
            6001,
            day,
            detail_source="detail",
            detail_endpoint=DETAIL_URL.format(job_id=6001),
            detail_extraction_method="jsonld",
            confidence=0.95,
            detail_observed_at=stamp,
            last_observed_at=stamp,
        )
        insert_job(conn, 6002, day)

    detail = client.get("/v1/jobs/6001")
    assert detail.status_code == 200
    prov = detail.json()["provenance"]
    assert prov["source_kind"] == "search"
    assert prov["extraction_method"] == "card_html"
    assert prov["detail_source"] == "detail"
    assert prov["detail_endpoint"] == DETAIL_URL.format(job_id=6001)
    assert prov["detail_extraction_method"] == "jsonld"
    assert prov["confidence"] == 0.95
    assert prov["confidence_label"] == "high"
    assert prov["detail_confidence"] == 0.95
    assert prov["first_observed_at"] and prov["last_observed_at"]
    assert prov["detail_observed_at"] == stamp

    fallback = client.get("/v1/jobs/6002")
    assert fallback.status_code == 200
    prov2 = fallback.json()["provenance"]
    assert prov2["derived"] is True
    assert prov2["source_kind"] == "search"
    assert prov2["extraction_method"] == "card_html"
    assert prov2["detail_source"] is None
    assert prov2["confidence"] == 0.5
    assert prov2["detail_confidence"] is None

    manifest = build_daily_export(day, include_provenance=True)
    assert manifest["rows"] == 2
    assert manifest["includes_provenance"] is True
    assert manifest["columns"] == CANONICAL_NAMES + PROVENANCE_NAMES
    assert len(manifest["columns"]) == 41
    parquet_path = settings.days_dir / f"day={day}" / "jobs.parquet"
    con = duckdb.connect()
    try:
        columns = [
            row[0]
            for row in con.execute(f"DESCRIBE SELECT * FROM read_parquet('{parquet_path}')").fetchall()
        ]
        assert [name for name in columns if name != "day"] == CANONICAL_NAMES + PROVENANCE_NAMES
        row1 = con.execute(
            "SELECT source_kind, extraction_method, confidence, detail_source, "
            "detail_endpoint, detail_extraction_method, detail_confidence, detail_observed_at "
            f"FROM read_parquet('{parquet_path}') WHERE job_id = 6001"
        ).fetchone()
        row2 = con.execute(
            "SELECT source_kind, extraction_method, confidence, detail_source, "
            "detail_endpoint, detail_extraction_method, detail_confidence, detail_observed_at "
            f"FROM read_parquet('{parquet_path}') WHERE job_id = 6002"
        ).fetchone()
    finally:
        con.close()
    assert row1 == (
        "search",
        "card_html",
        0.95,
        "detail",
        DETAIL_URL.format(job_id=6001),
        "jsonld",
        0.95,
        stamp,
    )
    assert row2 == ("search", "card_html", 0.5, None, None, None, None, None)

    default_manifest = build_daily_export(day)
    assert default_manifest["columns"] == CANONICAL_NAMES
    assert default_manifest["includes_provenance"] is False

    slice_out = build_slice(fmt="csv", day=day, include_provenance=True)
    assert slice_out["columns"] == CANONICAL_NAMES + PROVENANCE_NAMES
    assert slice_out["rows"] == 2
    with open(slice_out["path"], encoding="utf-8", newline="") as handle:
        header = next(csv.reader(handle))
    assert header == CANONICAL_NAMES + PROVENANCE_NAMES


def test_delete_range_removes_rows_files_and_audits(client, fresh_db):
    old_day = "2026-01-10"
    new_day = "2026-01-20"
    old_stamp = f"{old_day}T12:00:00Z"
    new_stamp = f"{new_day}T12:00:00Z"
    with db() as conn:
        insert_job(conn, 4001, old_day)
        insert_job(conn, 4002, new_day)
        insert_provenance(conn, 4001, old_day)
        insert_provenance(conn, 4002, new_day)
        conn.execute(
            "INSERT INTO job_events (job_id, event, observed_at) VALUES (4001, 'job.created', ?)",
            (old_stamp,),
        )
        conn.execute(
            "INSERT INTO job_events (job_id, event, observed_at) VALUES (4002, 'job.created', ?)",
            (new_stamp,),
        )
        conn.execute(
            "INSERT INTO leads (job_id, title, created_at) VALUES (4001, 'Old lead', ?)",
            (old_stamp,),
        )
        conn.execute(
            "INSERT INTO leads (job_id, title, created_at) VALUES (4002, 'New lead', ?)",
            (new_stamp,),
        )
        conn.execute(
            "INSERT INTO account_saved_jobs (account_id, job_id, saved_at) VALUES ('acct_1', 4001, ?)",
            (old_stamp,),
        )
        conn.execute(
            "INSERT INTO account_saved_jobs (account_id, job_id, saved_at) VALUES ('acct_1', 4002, ?)",
            (new_stamp,),
        )
        insert_endpoint(conn)
        insert_delivery(conn, 4001, old_stamp)
        insert_delivery(conn, 4002, new_stamp)
        insert_outbox(conn, "old_job_old_day", 4001, old_stamp, None)
        insert_outbox(conn, "new_job_new_day", 4002, new_stamp, None)

    old_dir = make_day_dir(old_day)
    new_dir = make_day_dir(new_day)
    old_slice = make_slice("slice-old.csv", old_day)
    new_slice = make_slice("slice-new.csv", new_day)

    response = client.post(
        "/v1/deletions",
        json={"date_from": old_day, "date_to": old_day, "actor": "tester"},
    )
    assert response.status_code == 200
    record = response.json()
    assert record["action"] == "delete_range"
    assert record["actor"] == "tester"
    assert record["date_from"] == old_day
    assert record["date_to"] == old_day
    counts = record["counts"]
    assert counts["jobs"] == 1
    assert counts["job_provenance"] == 1
    assert counts["job_events"] == 1
    assert counts["leads"] == 1
    assert counts["saved_jobs"] == 1
    assert counts["webhook_deliveries"] == 1
    assert counts["webhook_outbox"] == 1
    assert counts["exports"] == 1
    assert counts["export_files"] == 1
    assert record["deleted"] == counts
    assert str(old_dir) in record["files"]
    assert str(old_slice) in record["files"]
    assert not old_dir.exists() and new_dir.exists()
    assert not old_slice.exists() and new_slice.exists()

    with db() as conn:
        assert [r["job_id"] for r in conn.execute("SELECT job_id FROM jobs").fetchall()] == [4002]
        assert [r["job_id"] for r in conn.execute("SELECT job_id FROM job_provenance").fetchall()] == [4002]
        assert [r["job_id"] for r in conn.execute("SELECT job_id FROM job_events").fetchall()] == [4002]
        assert [r["job_id"] for r in conn.execute("SELECT job_id FROM leads").fetchall()] == [4002]
        assert [r["job_id"] for r in conn.execute("SELECT job_id FROM account_saved_jobs").fetchall()] == [4002]
        delivery_rows = conn.execute("SELECT payload_json FROM webhook_deliveries").fetchall()
        assert len(delivery_rows) == 1
        assert json.loads(delivery_rows[0]["payload_json"])["data"]["job_id"] == 4002
        outbox_keys = [r["outbox_key"] for r in conn.execute("SELECT outbox_key FROM webhook_outbox").fetchall()]
        assert outbox_keys == ["new_job_new_day"]
        audit = conn.execute("SELECT action, actor, counts_json, files_json FROM deletion_audit").fetchone()
        assert audit["action"] == "delete_range"
        assert audit["actor"] == "tester"
        assert json.loads(audit["files_json"]) == record["files"]

    history = client.get("/v1/deletions").json()
    assert history["total"] == 1
    assert history["data"][0]["action"] == "delete_range"

    policy = client.get("/v1/retention").json()
    assert policy["settings"]["job_retention_days"] == 0
    assert policy["settings"]["export_retention_days"] == 0
    assert policy["last_run"] is None

    run = client.post("/v1/retention/run", json={"actor": "api"})
    assert run.status_code == 200
    assert run.json()["action"] == "retention"
    assert run.json()["actor"] == "api"
    assert client.get("/v1/retention").json()["last_run"]["actor"] == "api"
    assert client.get("/v1/deletions").json()["total"] == 2


def test_retention_policy_applies_cutoffs(fresh_db, monkeypatch):
    old_day = "2025-12-20"
    recent_day = "2026-01-25"
    old_stamp = f"{old_day}T12:00:00Z"
    recent_stamp = f"{recent_day}T12:00:00Z"
    now = datetime(2026, 2, 1, 12, 0, tzinfo=timezone.utc)
    monkeypatch.setattr(settings, "job_retention_days", 30)
    monkeypatch.setattr(settings, "job_event_retention_days", 30)
    monkeypatch.setattr(settings, "webhook_delivery_retention_days", 30)
    monkeypatch.setattr(settings, "export_retention_days", 30)

    with db() as conn:
        insert_job(conn, 5001, old_day)
        insert_job(conn, 5002, recent_day)
        insert_provenance(conn, 5001, old_day)
        insert_provenance(conn, 5002, recent_day)
        conn.executemany(
            "INSERT INTO job_events (job_id, event, observed_at) VALUES (?, 'job.created', ?)",
            [(5001, old_stamp), (5002, old_stamp), (5002, recent_stamp)],
        )
        conn.execute(
            "INSERT INTO leads (job_id, title, created_at) VALUES (5001, 'Old', ?)",
            (old_stamp,),
        )
        conn.execute(
            "INSERT INTO leads (job_id, title, created_at) VALUES (5002, 'Recent', ?)",
            (recent_stamp,),
        )
        conn.execute(
            "INSERT INTO account_saved_jobs (account_id, job_id, saved_at) VALUES ('acct_1', 5001, ?)",
            (old_stamp,),
        )
        conn.execute(
            "INSERT INTO account_saved_jobs (account_id, job_id, saved_at) VALUES ('acct_1', 5002, ?)",
            (recent_stamp,),
        )
        insert_endpoint(conn)
        insert_delivery(conn, 5001, old_stamp)
        insert_delivery(conn, 5002, old_stamp)
        insert_delivery(conn, 5002, recent_stamp)
        insert_outbox(conn, "oldjob_pending", 5001, old_stamp, None)
        insert_outbox(conn, "recent_old_processed", 5002, old_stamp, old_stamp)
        insert_outbox(conn, "recent_old_pending", 5002, old_stamp, None)
        insert_outbox(conn, "recent_processed", 5002, recent_stamp, recent_stamp)

    old_dir = make_day_dir(old_day)
    recent_dir = make_day_dir(recent_day)
    old_slice = make_slice("old-slice.csv", old_day)
    recent_slice = make_slice("recent-slice.csv", recent_day)

    record = retention.apply_retention(now=now, actor="cron")
    assert record["action"] == "retention"
    assert record["actor"] == "cron"
    counts = record["counts"]
    assert counts["jobs"] == 1
    assert counts["job_provenance"] == 1
    assert counts["job_events"] == 2
    assert counts["leads"] == 1
    assert counts["saved_jobs"] == 1
    assert counts["webhook_deliveries"] == 2
    assert counts["webhook_outbox"] == 2
    assert counts["exports"] == 1
    assert counts["export_files"] == 1
    assert record["details"]["cutoffs"]["jobs_before"] == "2026-01-02T12:00:00Z"
    assert record["details"]["cutoffs"]["exports_before_day"] == "2026-01-02"
    assert str(old_dir) in record["files"]
    assert str(old_slice) in record["files"]
    assert not old_dir.exists() and recent_dir.exists()
    assert not old_slice.exists() and recent_slice.exists()

    with db() as conn:
        assert [r["job_id"] for r in conn.execute("SELECT job_id FROM jobs").fetchall()] == [5002]
        assert [r["job_id"] for r in conn.execute("SELECT job_id FROM job_provenance").fetchall()] == [5002]
        events = conn.execute("SELECT job_id, observed_at FROM job_events").fetchall()
        assert [(r["job_id"], r["observed_at"]) for r in events] == [(5002, recent_stamp)]
        assert [r["job_id"] for r in conn.execute("SELECT job_id FROM leads").fetchall()] == [5002]
        assert [r["job_id"] for r in conn.execute("SELECT job_id FROM account_saved_jobs").fetchall()] == [5002]
        deliveries = conn.execute("SELECT payload_json FROM webhook_deliveries").fetchall()
        assert len(deliveries) == 1
        payload = json.loads(deliveries[0]["payload_json"])
        assert payload["data"]["job_id"] == 5002
        assert payload["created_at"] == recent_stamp
        outbox_keys = sorted(
            r["outbox_key"] for r in conn.execute("SELECT outbox_key FROM webhook_outbox").fetchall()
        )
        assert outbox_keys == ["recent_old_pending", "recent_processed"]
        audit = conn.execute(
            "SELECT action, actor, counts_json FROM deletion_audit"
        ).fetchone()
        assert audit["action"] == "retention"
        assert audit["actor"] == "cron"
        assert json.loads(audit["counts_json"])["jobs"] == 1


def test_quality_methodology_and_sample_size(client, fresh_db):
    empty = client.get("/v1/quality").json()
    assert empty["latest"] is None
    assert empty["history"] == []
    assert empty["sample_size"] == 0
    assert set(empty["methodology"]["fields"]) == set(QUALITY_FIELDS)
    assert "local" in empty["methodology"]["scope"].lower()
    assert "not" in empty["methodology"]["scope"].lower()
    assert "total_jobs" in empty["methodology"]["sample_size_definition"]
    for field in QUALITY_FIELDS:
        meta = empty["methodology"]["fields"][field]
        assert meta["definition"]
        assert meta["filled_when"]

    day = "2026-03-01"
    with db() as conn:
        insert_job(conn, 7001, day, description="Role text", salary_min=100000, seniority="Mid-Senior level", employment_type="Full-time", job_functions='["Engineering"]', skills='["Python"]')
        insert_job(conn, 7002, day)
        insert_job(conn, 7003, day)
        insert_job(conn, 7004, day)
        snapshot = snapshot_quality(conn, now=f"{day}T12:00:00Z")
        assert snapshot["sample_size"] == 4
        assert snapshot["total_jobs"] == 4

    payload = client.get("/v1/quality").json()
    assert payload["sample_size"] == 4
    latest = payload["latest"]
    assert latest["sample_size"] == 4
    assert latest["total_jobs"] == 4
    assert latest["fill"]["title"] == 100.0
    assert latest["fill"]["description"] == 25.0
    assert latest["fill"]["salary_min"] == 25.0
    assert latest["fill"]["seniority"] == 25.0
    assert latest["fill"]["employment_type"] == 25.0
    assert latest["fill"]["job_functions"] == 25.0
    assert latest["fill"]["skills"] == 25.0
    assert len(payload["history"]) == 1
