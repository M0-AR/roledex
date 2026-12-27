import hashlib
import hmac
import json

import httpx
import pytest
from fastapi.testclient import TestClient

from app.collector.http import GuestClient
from app.collector.runner import run_watchlist
from app.db import db, now_iso
from app.main import create_app
from app.service import webhooks

CARD = """
<li>
  <div class="base-card" data-entity-urn="urn:li:jobPosting:{job_id}">
    <img data-delayed-url="https://media.licdn.com/logo-{job_id}.png">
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


def _run_client(state):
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


@pytest.fixture()
def client(fresh_db):
    app = create_app()
    with TestClient(app) as test_client:
        yield test_client


def _signature_parts(header):
    return dict(part.split("=", 1) for part in header.split(","))


def test_status_policy_and_usage(client):
    status = client.get("/status")
    assert status.status_code == 200
    body = status.json()
    assert body["status"] == "ok"
    assert body["version"] == "0.2.0"
    assert body["database"]["jobs"] == 0
    assert "scheduler" in body and "webhooks" in body

    assert client.get("/v1/status").json()["name"] == body["name"]
    policy = client.get("/v1/data-policy")
    assert policy.status_code == 200
    assert policy.json()["version"] == "2026-12-20"
    assert "jobs" in policy.json()["retention"]

    usage = client.get("/v1/usage")
    assert usage.status_code == 200
    payload = usage.json()
    assert payload["key"].startswith("lf_")
    assert "…" in payload["key"]
    assert payload["credits_enabled"] is True
    assert payload["totals"]["net"] == 0
    assert payload["by_operation"] == []


def test_job_events_changes_and_webhook_delivery(client, monkeypatch):
    calls = []

    def fake_post(url, body, headers):
        calls.append((url, body, headers))
        return httpx.Response(200)

    monkeypatch.setattr(webhooks, "_post", fake_post)

    created = client.post(
        "/v1/webhooks",
        json={"url": "https://example.test/hook", "events": ["job.created"]},
    )
    assert created.status_code == 201
    endpoint = created.json()
    assert endpoint["secret"].startswith("whsec_")
    assert endpoint["events"] == ["job.created"]
    endpoint_id = endpoint["id"]

    listed = client.get("/v1/webhooks").json()["data"]
    assert len(listed) == 1
    assert "secret" not in listed[0]
    assert listed[0]["secret_suffix"] == endpoint["secret"][-4:]

    state = {
        "pages": {0: [CARD.format(job_id=1001, title="Senior Data Engineer")]},
        "details": {1001: _detail_html("Senior Data Engineer", "Python and Docker role.")},
    }
    with db() as conn:
        watchlist_id = _add_watchlist(conn)
    with _run_client(state) as collector:
        summary = run_watchlist(watchlist_id, client=collector)
    assert summary["new_jobs"] == 1 and summary["errors"] == []

    events = client.get("/v1/jobs/1001/events")
    assert events.status_code == 200
    event_payload = events.json()
    assert event_payload["total"] >= 1
    kinds = [item["event"] for item in event_payload["data"]]
    assert "job.created" in kinds
    assert "job.updated" in kinds

    changes = client.get("/v1/changes", params={"event": "job.created"}).json()
    assert changes["total"] == 1
    assert changes["data"][0]["job_id"] == 1001

    assert len(calls) == 1
    url, body, headers = calls[0]
    assert url == "https://example.test/hook"
    assert headers["X-Roledex-Event"] == "job.created"
    assert headers["X-Roledex-Delivery"].startswith("evt_")
    parts = _signature_parts(headers["X-Roledex-Signature"])
    expected = hmac.new(
        endpoint["secret"].encode(),
        f"{parts['t']}.".encode() + body,
        hashlib.sha256,
    ).hexdigest()
    assert parts["v1"] == expected

    deliveries = client.get(f"/v1/webhooks/{endpoint_id}/deliveries").json()
    assert deliveries["total"] == 1
    assert deliveries["data"][0]["status_code"] == 200
    assert deliveries["data"][0]["event"] == "job.created"

    test_delivery = client.post(f"/v1/webhooks/{endpoint_id}/test")
    assert test_delivery.status_code == 200
    assert test_delivery.json()["delivered"] is True
    assert test_delivery.json()["event"] == "webhook.test"

    deleted = client.delete(f"/v1/webhooks/{endpoint_id}")
    assert deleted.status_code == 200
    assert client.get(f"/v1/webhooks/{endpoint_id}/deliveries").status_code == 404
