import hashlib
import hmac
import json
from datetime import datetime, timedelta, timezone

import httpx
import pytest
from fastapi.testclient import TestClient

from app.collector.http import GuestClient
from app.collector.runner import run_watchlist
from app.config import settings
from app.db import db, init_db, now_iso
from app.main import create_app
from app.service import job_events, webhooks
from app.service.export import build_daily_export, finalize_due_exports

CARD = """
<li>
  <div class="base-card" data-entity-urn="urn:li:jobPosting:{job_id}">
    <h3 class="base-search-card__title">{title}</h3>
    <h4 class="base-search-card__subtitle">
      <a class="hidden-nested-link" href="https://www.linkedin.com/company/acme-corp">Acme Corp</a>
    </h4>
    <div class="job-search-card__location">Austin, TX (Hybrid)</div>
    <time datetime="2026-12-18">2 days ago</time>
    <a class="base-card__full-link" href="https://www.linkedin.com/jobs/view/x-{job_id}">x</a>
  </div>
</li>
"""


def _detail_html(title, description):
    posting = {
        "@context": "https://schema.org",
        "@type": "JobPosting",
        "title": title,
        "description": f"<p>{description}</p>",
        "datePosted": "2026-12-10T09:00:00.000Z",
        "employmentType": "FULL_TIME",
        "hiringOrganization": {
            "name": "Acme Corp",
            "sameAs": "https://www.linkedin.com/company/acme-corp",
        },
        "jobLocation": {
            "address": {
                "addressLocality": "Austin",
                "addressRegion": "TX",
                "addressCountry": "US",
            }
        },
    }
    return f'<script type="application/ld+json">{json.dumps(posting)}</script>'


def _handler(state):
    def handler(request: httpx.Request) -> httpx.Response:
        path = request.url.path
        if path.endswith("/seeMoreJobPostings/search"):
            start = int(request.url.params.get("start", 0))
            return httpx.Response(200, text="<ul>" + "".join(state["pages"].get(start, [])) + "</ul>")
        if "/jobs-guest/jobs/api/jobPosting/" in path:
            job_id = int(path.rsplit("/", 1)[-1])
            spec = state["details"].get(job_id)
            if spec is None:
                return httpx.Response(404)
            return httpx.Response(200, text=spec)
        return httpx.Response(404)

    return handler


def _collector(state):
    return GuestClient(
        delay_min=0,
        delay_max=0,
        robots_policy="off",
        transport=httpx.MockTransport(_handler(state)),
        backoff_base=0,
        max_attempts=1,
    )


def _add_watchlist(conn):
    cur = conn.execute(
        "INSERT INTO watchlists (name, keywords, location, filters_json, active, created_at) "
        "VALUES (?, ?, ?, ?, ?, ?)",
        ("Test", "data engineer", "Austin, TX", "{}", 1, now_iso()),
    )
    conn.execute(
        "INSERT INTO collector_state (key, value) VALUES ('page_size', '10') "
        "ON CONFLICT(key) DO UPDATE SET value = excluded.value"
    )
    return cur.lastrowid


def _parse_signature(header):
    parts = header.split(",")
    t = None
    signatures = []
    for part in parts:
        key, value = part.split("=", 1)
        if key == "t":
            t = value
        elif key == "v1":
            signatures.append(value)
    return t, signatures


def _valid(secret, t, body, signature):
    expected = hmac.new(
        secret.encode(), f"{t}.".encode() + body, hashlib.sha256
    ).hexdigest()
    return hmac.compare_digest(expected, signature)


@pytest.fixture()
def client(fresh_db):
    app = create_app()
    with TestClient(app) as test_client:
        yield test_client


def _seed_events():
    with db() as conn:
        for job_id in range(1, 6):
            conn.execute(
                "INSERT OR IGNORE INTO jobs (job_id, title, company_name, company_slug, company_id, source, first_seen_at, last_seen_at) "
                "VALUES (?, ?, 'Acme Corp', 'acme-corp', 42, 'search', ?, ?)",
                (job_id, f"Role {job_id}", now_iso(), now_iso()),
            )
        kinds = ["job.created", "job.updated", "job.updated", "job.closed", "job.reopened", "job.updated"]
        for idx, kind in enumerate(kinds):
            job_id = (idx % 5) + 1
            job_events.record(
                conn,
                job_id,
                kind,
                {"title": {"from": "old", "to": f"new-{idx}"}},
                observed_at=f"2026-12-20T10:00:{idx:02d}Z",
            )


def test_change_feed_cursor_pagination_ordering_and_filters(client):
    _seed_events()
    all_ids = []
    cursor = 0
    while True:
        page = client.get("/v1/changes", params={"cursor": cursor, "limit": 2})
        assert page.status_code == 200
        body = page.json()
        assert body["total"] == 6
        assert body["page"] == 1
        all_ids.extend(item["id"] for item in body["data"])
        if not body["has_more"]:
            break
        assert body["next_cursor"] == body["data"][-1]["id"]
        cursor = body["next_cursor"]
    assert len(all_ids) == 6
    assert len(set(all_ids)) == 6
    assert all_ids == sorted(all_ids)

    by_job = client.get("/v1/changes", params={"job_id": 1, "cursor": 0}).json()
    assert by_job["total"] == 2
    assert {item["job_id"] for item in by_job["data"]} == {1}
    single = client.get("/v1/changes", params={"job_id": 2}).json()
    assert single["total"] == 1

    updated = client.get("/v1/changes", params={"category": "updated"}).json()
    assert updated["total"] == 3
    assert {item["event"] for item in updated["data"]} == {"job.updated"}

    lifecycle = client.get("/v1/changes", params={"category": "lifecycle"}).json()
    assert lifecycle["total"] == 3
    assert {item["event"] for item in lifecycle["data"]} == {
        "job.created",
        "job.closed",
        "job.reopened",
    }

    company = client.get("/v1/changes", params={"company": "Acme Corp"}).json()
    assert company["total"] == 6
    company_partial = client.get("/v1/changes", params={"company": "acme"}).json()
    assert company_partial["total"] == 6
    company_id = client.get("/v1/changes", params={"company": "42"}).json()
    assert company_id["total"] == 6

    invalid = client.get("/v1/changes", params={"category": "nonsense"})
    assert invalid.status_code == 422
    assert invalid.json()["error"]["code"] == "validation_error"

    legacy = client.get("/v1/changes", params={"since": "2026-12-20T10:00:03Z", "limit": 2}).json()
    assert legacy["total"] == 3
    assert legacy["has_more"] is True
    assert legacy["next_cursor"] == legacy["data"][0]["id"]
    assert [item["id"] for item in legacy["data"]] == sorted(
        [item["id"] for item in legacy["data"]], reverse=True
    )


def test_change_feed_cursor_safe_during_concurrent_inserts(client):
    _seed_events()
    first = client.get("/v1/changes", params={"cursor": 0, "limit": 2}).json()
    first_ids = [item["id"] for item in first["data"]]
    with db() as conn:
        new_id = job_events.record(conn, 1, "job.updated", observed_at="2026-12-20T11:00:00Z")
    assert new_id > max(first_ids)
    second = client.get("/v1/changes", params={"cursor": first["next_cursor"], "limit": 2}).json()
    third = client.get("/v1/changes", params={"cursor": second["next_cursor"], "limit": 2}).json()
    fourth = client.get("/v1/changes", params={"cursor": third["next_cursor"], "limit": 2}).json()
    collected = first_ids + [item["id"] for item in second["data"]]
    collected += [item["id"] for item in third["data"]]
    collected += [item["id"] for item in fourth["data"]]
    assert collected == sorted(set(collected))
    assert new_id in collected
    assert len(collected) == 7


def test_change_feed_retention_metadata_and_expired_cursor(client, monkeypatch):
    _seed_events()
    with db() as conn:
        ids = [row["id"] for row in conn.execute("SELECT id FROM job_events ORDER BY id").fetchall()]
        conn.execute("DELETE FROM job_events WHERE id IN (?, ?)", (ids[0], ids[1]))
        oldest = ids[2]
    expired = client.get("/v1/changes", params={"cursor": 0}).json()
    meta = expired["retention"]
    assert meta["policy"] == "indefinite"
    assert meta["days"] is None
    assert meta["oldest_event_id"] == oldest
    assert meta["cursor_before_retention"] is True
    assert meta["cursor_expired"] is True
    assert expired["data"][0]["id"] == oldest

    current = client.get("/v1/changes", params={"cursor": oldest - 1}).json()
    assert current["retention"]["cursor_before_retention"] is False
    assert current["retention"]["cursor_expired"] is False

    monkeypatch.setattr(settings, "job_event_retention_days", 7)
    policy = client.get("/v1/changes").json()["retention"]
    assert policy["policy"] == "days"
    assert policy["days"] == 7


def test_webhook_failed_delivery_replay_keeps_event_id(client, monkeypatch):
    monkeypatch.setattr(settings, "webhook_max_attempts", 1)
    monkeypatch.setattr(settings, "webhook_backoff_seconds", 0)
    status = {"code": 500}
    calls = []

    def fake_post(url, body, headers):
        calls.append((url, body, headers))
        return httpx.Response(status["code"])

    monkeypatch.setattr(webhooks, "_post", fake_post)
    endpoint = client.post(
        "/v1/webhooks", json={"url": "https://example.test/hook", "events": ["*"]}
    ).json()
    endpoint_id = endpoint["id"]

    failed = client.post(f"/v1/webhooks/{endpoint_id}/test").json()
    assert failed["delivered"] is False
    assert failed["status_code"] == 500
    assert failed["error_type"] == "retryable_http"
    assert failed["error_retryable"] is True
    assert failed["attempts"] == 1
    event_id = failed["event_id"]
    delivery_id = failed["id"]
    original_body = calls[0][1]
    original_headers = calls[0][2]

    status["code"] = 200
    replayed = client.post(
        f"/v1/webhooks/{endpoint_id}/deliveries/{delivery_id}/replay"
    ).json()
    assert replayed["id"] == delivery_id
    assert replayed["event_id"] == event_id
    assert replayed["idempotency_key"] == event_id
    assert replayed["delivered"] is True
    assert replayed["replayed"] is True
    assert replayed["attempts"] == 2
    assert replayed["status_code"] == 200
    assert calls[-1][1] == original_body
    assert calls[-1][2]["X-Roledex-Idempotency-Key"] == event_id
    assert calls[-1][2]["X-Roledex-Delivery"] == original_headers["X-Roledex-Delivery"]

    deliveries = client.get(f"/v1/webhooks/{endpoint_id}/deliveries").json()
    assert deliveries["total"] == 1
    row = deliveries["data"][0]
    assert row["id"] == delivery_id
    assert row["event_id"] == event_id
    assert row["delivered"] is True
    assert row["replayed_at"] is not None
    assert row["attempts"] == 2


def test_webhook_error_classification_response_limit_and_retries(client, monkeypatch):
    monkeypatch.setattr(settings, "webhook_max_attempts", 1)
    monkeypatch.setattr(settings, "webhook_backoff_seconds", 0)
    monkeypatch.setattr(settings, "webhook_max_response_bytes", 8)
    endpoint = client.post(
        "/v1/webhooks", json={"url": "https://example.test/hook", "events": ["*"]}
    ).json()
    endpoint_id = endpoint["id"]

    monkeypatch.setattr(webhooks, "_post", lambda url, body, headers: httpx.Response(200, content=b"x" * 9))
    too_large = client.post(f"/v1/webhooks/{endpoint_id}/test").json()
    assert too_large["delivered"] is False
    assert too_large["error_type"] == "response_too_large"
    assert too_large["error_retryable"] is False
    assert too_large["response_bytes"] == 9
    assert too_large["attempts"] == 1

    def timeout_post(url, body, headers):
        raise httpx.ReadTimeout("timed out")

    monkeypatch.setattr(webhooks, "_post", timeout_post)
    timed_out = client.post(f"/v1/webhooks/{endpoint_id}/test").json()
    assert timed_out["delivered"] is False
    assert timed_out["error_type"] == "timeout"
    assert timed_out["error_retryable"] is True
    assert timed_out["status_code"] is None
    assert timed_out["attempts"] == 1

    monkeypatch.setattr(webhooks, "_post", lambda url, body, headers: httpx.Response(400))
    bad = client.post(f"/v1/webhooks/{endpoint_id}/test").json()
    assert bad["error_type"] == "http_error"
    assert bad["error_retryable"] is False
    assert bad["status_code"] == 400

    monkeypatch.setattr(settings, "webhook_max_attempts", 2)
    attempts = {"count": 0}

    def flaky(url, body, headers):
        attempts["count"] += 1
        return httpx.Response(503)

    monkeypatch.setattr(webhooks, "_post", flaky)
    retried = client.post(f"/v1/webhooks/{endpoint_id}/test").json()
    assert retried["delivered"] is False
    assert retried["error_type"] == "retryable_http"
    assert retried["error_retryable"] is True
    assert retried["attempts"] == 2
    assert attempts["count"] == 2


def test_webhook_secret_rotation_dual_signatures_and_masking(client, monkeypatch, caplog):
    calls = []

    def fake_post(url, body, headers):
        calls.append(headers)
        return httpx.Response(200)

    monkeypatch.setattr(webhooks, "_post", fake_post)
    created = client.post(
        "/v1/webhooks", json={"url": "https://example.test/hook", "events": ["*"]}
    ).json()
    endpoint_id = created["id"]
    old_secret = created["secret"]
    new_secret = "whsec_rotated_secret_value_98765"
    rotated = client.post(
        f"/v1/webhooks/{endpoint_id}/rotate-secret",
        json={"secret": new_secret, "overlap_seconds": 120},
    )
    assert rotated.status_code == 200
    body = rotated.json()
    assert body["secret"] == new_secret
    assert body["secret_version"] == 2
    assert body["previous_secret_active"] is True
    assert body["previous_secret_suffix"] == old_secret[-4:]
    assert body["previous_secret_version"] == 1
    assert set(body["signing_versions"]) == {1, 2}
    assert old_secret not in json.dumps({k: v for k, v in body.items() if k != "previous_secret_suffix"})

    listed = client.get("/v1/webhooks").json()["data"]
    assert "secret" not in listed[0]
    assert old_secret not in json.dumps(listed)
    assert new_secret not in json.dumps(listed)
    assert listed[0]["previous_secret_suffix"] == old_secret[-4:]

    bodies = []

    def capture_post(url, payload, hdrs):
        bodies.append(payload)
        calls.append(hdrs)
        return httpx.Response(200)

    monkeypatch.setattr(webhooks, "_post", capture_post)
    client.post(f"/v1/webhooks/{endpoint_id}/test")
    headers = calls[-1]
    assert headers["X-Roledex-Signature-Version"] == "2"
    t, signatures = _parse_signature(headers["X-Roledex-Signature"])
    assert len(signatures) == 2
    body_bytes = bodies[-1]
    assert _valid(old_secret, t, body_bytes, signatures[0])
    assert _valid(new_secret, t, body_bytes, signatures[1])
    assert _valid(old_secret, t, body_bytes, signatures[1]) is False

    third = "whsec_third_secret_value_55555"
    rotated_off = client.post(
        f"/v1/webhooks/{endpoint_id}/rotate-secret",
        json={"secret": third, "overlap_seconds": 0},
    ).json()
    assert rotated_off["previous_secret_active"] is False
    assert rotated_off["previous_secret_suffix"] is None
    assert rotated_off["signing_versions"] == [3]
    client.post(f"/v1/webhooks/{endpoint_id}/test")
    body_bytes = bodies[-1]
    t, signatures = _parse_signature(calls[-1]["X-Roledex-Signature"])
    assert len(signatures) == 1
    assert _valid(third, t, body_bytes, signatures[0])
    assert _valid(new_secret, t, body_bytes, signatures[0]) is False

    assert old_secret not in caplog.text
    assert new_secret not in caplog.text
    assert third not in caplog.text


def test_webhook_schema_migration_backfills_columns(fresh_db):
    with db() as conn:
        conn.execute("DROP TABLE webhook_deliveries")
        conn.execute("DROP TABLE webhook_endpoints")
        conn.executescript(
            """
            CREATE TABLE webhook_endpoints (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                url TEXT NOT NULL,
                secret TEXT NOT NULL,
                events TEXT NOT NULL DEFAULT '*',
                description TEXT,
                active INTEGER NOT NULL DEFAULT 1,
                created_at TEXT NOT NULL,
                last_success_at TEXT,
                last_failure_at TEXT
            );
            CREATE TABLE webhook_deliveries (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                endpoint_id INTEGER NOT NULL,
                event TEXT NOT NULL,
                payload_json TEXT NOT NULL,
                status_code INTEGER,
                error TEXT,
                attempts INTEGER NOT NULL DEFAULT 0,
                created_at TEXT NOT NULL,
                delivered_at TEXT
            );
            INSERT INTO webhook_endpoints (url, secret, events, active, created_at)
            VALUES ('https://example.test/hook', 'whsec_legacy', '*', 1, '2026-12-20T00:00:00Z');
            INSERT INTO webhook_deliveries (endpoint_id, event, payload_json, status_code, attempts, created_at, delivered_at)
            VALUES (1, 'job.created', '{"id":"evt_legacy","event":"job.created"}', 200, 1, '2026-12-20T00:00:00Z', '2026-12-20T00:00:01Z');
            """
        )
    init_db()
    with db() as conn:
        endpoint_cols = {row["name"] for row in conn.execute("PRAGMA table_info(webhook_endpoints)").fetchall()}
        assert {"secret_version", "previous_secret", "previous_secret_version", "previous_secret_expires_at"} <= endpoint_cols
        endpoint = conn.execute("SELECT * FROM webhook_endpoints WHERE id = 1").fetchone()
        assert endpoint["secret_version"] == 1
        assert endpoint["previous_secret"] is None
        delivery_cols = {row["name"] for row in conn.execute("PRAGMA table_info(webhook_deliveries)").fetchall()}
        assert {"event_id", "idempotency_key", "error_type", "error_retryable", "response_bytes", "replayed_at", "last_attempt_at"} <= delivery_cols
        delivery = conn.execute("SELECT * FROM webhook_deliveries WHERE id = 1").fetchone()
        assert delivery["event_id"] == "evt_legacy"
        assert delivery["idempotency_key"] == "evt_legacy"
        assert conn.execute("SELECT COUNT(*) FROM webhook_outbox").fetchone()[0] == 0


def test_outbox_dispatches_job_watchlist_and_dataset_events_once(client, monkeypatch, fresh_db):
    calls = []

    def fake_post(url, body, headers):
        calls.append((headers, json.loads(body)))
        return httpx.Response(200)

    monkeypatch.setattr(webhooks, "_post", fake_post)
    endpoint = client.post(
        "/v1/webhooks", json={"url": "https://example.test/hook", "events": ["*"]}
    ).json()
    state = {
        "pages": {0: [CARD.format(job_id=1001, title="Senior Data Engineer")]},
        "details": {1001: _detail_html("Senior Data Engineer", "Python and Docker role.")},
    }
    with db() as conn:
        watchlist_id = _add_watchlist(conn)
    with _collector(state) as collector:
        run_watchlist(watchlist_id, client=collector)

    kinds = [item[0]["X-Roledex-Event"] for item in calls]
    assert sorted(kinds) == ["job.created", "job.updated", "watchlist.run.completed"]
    event_ids = [item[0]["X-Roledex-Event-Id"] for item in calls]
    assert len(set(event_ids)) == 3
    with db() as conn:
        rows = conn.execute("SELECT event, status, attempts FROM webhook_outbox ORDER BY id").fetchall()
    assert len(rows) == 3
    assert all(row["status"] == "done" and row["attempts"] == 1 for row in rows)

    webhooks.drain_outbox()
    assert len(calls) == 3

    old_day = (datetime.now(timezone.utc) - timedelta(days=10)).strftime("%Y-%m-%d")
    with db() as conn:
        conn.execute(
            "INSERT INTO jobs (job_id, title, source, first_seen_at, last_seen_at) VALUES (2002, 'Exported', 'search', ?, ?)",
            (f"{old_day}T01:00:00Z", f"{old_day}T01:00:00Z"),
        )
    build_daily_export(old_day)
    build_daily_export(old_day)
    webhooks.drain_outbox()
    dataset_calls = [item for item in calls if item[0]["X-Roledex-Event"] == "dataset.finalized"]
    assert len(dataset_calls) == 1
    assert dataset_calls[0][1]["data"]["day"] == old_day
    assert dataset_calls[0][1]["id"] == dataset_calls[0][0]["X-Roledex-Idempotency-Key"]
    with db() as conn:
        pending = conn.execute("SELECT COUNT(*) FROM webhook_outbox WHERE processed_at IS NULL").fetchone()[0]
        rows = conn.execute("SELECT status FROM webhook_outbox WHERE event = 'dataset.finalized'").fetchall()
    assert pending == 0
    assert len(rows) == 1 and rows[0]["status"] == "done"
    assert endpoint["id"] > 0


def test_outbox_failed_delivery_is_not_auto_replayed(client, monkeypatch):
    monkeypatch.setattr(settings, "webhook_max_attempts", 1)
    monkeypatch.setattr(settings, "webhook_backoff_seconds", 0)
    calls = {"count": 0}

    def fake_post(url, body, headers):
        calls["count"] += 1
        return httpx.Response(500)

    monkeypatch.setattr(webhooks, "_post", fake_post)
    client.post("/v1/webhooks", json={"url": "https://example.test/hook", "events": ["job.created"]})
    webhooks.enqueue_event("job.created", {"job_id": 1, "event_id": 1}, key="job_event:1")
    webhooks.drain_outbox()
    webhooks.drain_outbox()
    assert calls["count"] == 1
    with db() as conn:
        row = conn.execute("SELECT status, processed_at, last_error FROM webhook_outbox").fetchone()
    assert row["status"] == "failed"
    assert row["processed_at"] is not None
    assert "retryable_http" in row["last_error"]


def test_finalize_due_exports_with_stamp_enqueues_dataset_finalized(client, monkeypatch):
    calls = []

    def fake_post(url, body, headers):
        calls.append((headers, json.loads(body)))
        return httpx.Response(200)

    monkeypatch.setattr(webhooks, "_post", fake_post)
    client.post("/v1/webhooks", json={"url": "https://example.test/hook", "events": ["dataset.finalized"]})
    today = datetime.now(timezone.utc).strftime("%Y-%m-%d")
    manifest = build_daily_export(today)
    assert manifest["finalized"] is False
    future = (datetime.now(timezone.utc) + timedelta(days=30)).isoformat(timespec="seconds").replace("+00:00", "Z")
    finalized = finalize_due_exports(stamp=future)
    assert any(item["day"] == today and item["finalized"] is True for item in finalized)
    webhooks.drain_outbox()
    assert len(calls) == 1
    assert calls[0][0]["X-Roledex-Event"] == "dataset.finalized"
    assert calls[0][1]["data"]["day"] == today
    assert calls[0][1]["data"]["finalized"] is True
    finalized_again = finalize_due_exports(stamp=future)
    webhooks.drain_outbox()
    assert not any(item["day"] == today for item in finalized_again)
    assert len(calls) == 1
