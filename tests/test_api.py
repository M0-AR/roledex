import hashlib
import json
from datetime import datetime, timedelta, timezone
from pathlib import Path

import duckdb
import pytest
from fastapi.testclient import TestClient

from app.config import settings
from app.db import db
from app.main import create_app


def iso(dt: datetime) -> str:
    return dt.strftime("%Y-%m-%dT%H:%M:%SZ")


def insert_row(table: str, values: dict) -> None:
    cols = ", ".join(values.keys())
    marks = ", ".join(["?"] * len(values))
    with db() as conn:
        conn.execute(f"INSERT INTO {table} ({cols}) VALUES ({marks})", list(values.values()))


@pytest.fixture()
def client(fresh_db):
    app = create_app()
    with TestClient(app) as test_client:
        yield test_client


def job_row(job_id: int, **overrides) -> dict:
    now = datetime.now(timezone.utc)
    base = {
        "job_id": job_id,
        "title": "Untitled",
        "company_name": "Company",
        "company_slug": None,
        "location": "Somewhere",
        "city": None,
        "region": None,
        "country_code": None,
        "workplace_type": None,
        "seniority": None,
        "employment_type": None,
        "job_functions": "[]",
        "industries": "[]",
        "industry_ids": "[]",
        "posted_at": now.strftime("%Y-%m-%d"),
        "description": None,
        "description_html": None,
        "salary_min": None,
        "salary_max": None,
        "salary_currency": None,
        "salary_period": None,
        "salary_annual_usd_min": None,
        "salary_annual_usd_max": None,
        "salary_source": None,
        "salary_raw": None,
        "applicant_count": None,
        "easy_apply": None,
        "offsite_apply": None,
        "detail_status": "card",
        "source": "linkedin_guest",
        "first_seen_at": iso(now),
        "last_seen_at": iso(now),
        "closed_at": None,
        "skills": "[]",
        "quality_score": 50.0,
    }
    base.update(overrides)
    return base


def seed_jobs() -> None:
    now = datetime.now(timezone.utc)
    today = now.strftime("%Y-%m-%d")
    old = (now - timedelta(days=10)).strftime("%Y-%m-%d")
    insert_row(
        "companies",
        {
            "company_id": 501,
            "slug": "acme-analytics",
            "name": "Acme Analytics",
            "logo_url": "https://img.test/acme.png",
            "industry": "Software",
            "size_min": 51,
            "size_max": 200,
            "member_count": 300,
            "hq": "Austin, TX",
            "website": "https://acme.test",
            "first_seen_at": iso(now),
            "last_seen_at": iso(now),
        },
    )
    insert_row(
        "companies",
        {
            "slug": "beta-gmbh",
            "name": "Beta GmbH",
            "first_seen_at": iso(now),
            "last_seen_at": iso(now),
        },
    )
    insert_row(
        "jobs",
        job_row(
            1001,
            title="Senior Data Engineer",
            company_id=501,
            company_name="Acme Analytics",
            company_slug="acme-analytics",
            location="Austin, TX, US",
            city="Austin",
            region="TX",
            country_code="US",
            workplace_type="remote",
            seniority="Mid-Senior level",
            employment_type="Full-time",
            job_functions='["Engineering"]',
            industries='["Software"]',
            industry_ids='["4"]',
            posted_at=today,
            description="Build data pipelines with Python, SQL and Spark.",
            description_html="<p>Build pipelines</p>",
            salary_min=150000.0,
            salary_max=180000.0,
            salary_currency="USD",
            salary_period="year",
            salary_annual_usd_min=150000.0,
            salary_annual_usd_max=180000.0,
            salary_source="description",
            salary_raw="$150,000 - $180,000 per year",
            applicant_count=40,
            easy_apply=1,
            detail_status="full",
            skills='["Python", "SQL", "Spark"]',
            dedupe_hash="h1",
            quality_score=95.0,
            detail_fetched_at=iso(now),
        ),
    )
    insert_row(
        "jobs",
        job_row(
            1002,
            title="Data Engineer",
            company_name="Beta GmbH",
            company_slug="beta-gmbh",
            location="Berlin, DE",
            city="Berlin",
            country_code="DE",
            seniority="Associate",
            employment_type="Full-time",
            posted_at=today,
            description="Data pipelines with Python and Airflow.",
            detail_status="full",
            skills='["Python", "Airflow"]',
            quality_score=70.0,
        ),
    )
    insert_row(
        "jobs",
        job_row(
            1003,
            title="Frontend Developer",
            company_name="Gamma",
            company_slug="gamma",
            location="London, UK",
            country_code="GB",
            workplace_type="hybrid",
            seniority="Entry level",
            employment_type="Contract",
            posted_at=old,
            description="React and TypeScript",
            detail_status="full",
            skills='["TypeScript", "React"]',
            quality_score=60.0,
        ),
    )
    insert_row(
        "jobs",
        job_row(
            1004,
            title="Senior Data Engineer",
            company_id=501,
            company_name="Acme Analytics",
            company_slug="acme-analytics",
            location="Austin, TX, US",
            country_code="US",
            posted_at=today,
            description="Closed role",
            closed_at=iso(now),
            skills='["Python"]',
            quality_score=90.0,
        ),
    )


@pytest.fixture()
def seeded(fresh_db):
    seed_jobs()


def ids(response) -> list[int]:
    return [item["job_id"] for item in response.json()["data"]]


def test_health_llms_metrics(client):
    health = client.get("/health")
    assert health.status_code == 200
    body = health.json()
    assert body["status"] == "ok"
    assert body["jobs"] == 0
    assert body["version"] == "0.2.0"

    llms = client.get("/llms.txt")
    assert llms.status_code == 200
    assert "search_jobs" in llms.text
    assert "/v1/jobs" in llms.text

    metrics = client.get("/metrics").json()
    assert metrics["jobs_total"] == 0
    assert "ai_configured" in metrics


def test_search_query_and_filters(client, seeded):
    res = client.get("/v1/jobs", params={"q": "data engineer"})
    assert res.status_code == 200
    payload = res.json()
    assert payload["total"] == 2
    assert set(ids(res)) == {1001, 1002}
    assert "description" not in payload["data"][0]
    first = next(item for item in payload["data"] if item["job_id"] == 1001)
    assert first["skills"] == ["Python", "SQL", "Spark"]
    assert first["easy_apply"] is True
    assert first["salary_annual_usd_min"] == 150000.0

    assert ids(client.get("/v1/jobs", params={"q": "airflow"})) == [1002]
    assert ids(client.get("/v1/jobs", params={"q": "python"})) and set(
        ids(client.get("/v1/jobs", params={"q": "python"}))
    ) == {1001, 1002}

    assert ids(client.get("/v1/jobs", params={"country": "us"})) == [1001]
    assert set(ids(client.get("/v1/jobs", params={"include_closed": "true"}))) == {1001, 1002, 1003, 1004}

    assert ids(client.get("/v1/jobs", params={"seniority": "senior"})) == [1001]
    assert ids(client.get("/v1/jobs", params={"seniority": "Mid-Senior level"})) == [1001]
    assert ids(client.get("/v1/jobs", params={"seniority": "associate"})) == [1002]
    assert ids(client.get("/v1/jobs", params={"seniority": "entry"})) == [1003]
    assert set(ids(client.get("/v1/jobs", params={"employment": "full-time"}))) == {1001, 1002}
    assert ids(client.get("/v1/jobs", params={"employment": "Contract"})) == [1003]
    assert ids(client.get("/v1/jobs", params={"workplace": "remote"})) == [1001]
    assert ids(client.get("/v1/jobs", params={"workplace": "hybrid"})) == [1003]
    assert ids(client.get("/v1/jobs", params={"salary": "1"})) == [1001]
    assert ids(client.get("/v1/jobs", params={"skills": "python,sql"})) == [1001]
    assert ids(client.get("/v1/jobs", params={"skills": "python,airflow"})) == [1002]
    assert set(ids(client.get("/v1/jobs", params={"posted": "7d"}))) == {1001, 1002}
    assert set(ids(client.get("/v1/jobs", params={"posted": "30d"}))) == {1001, 1002, 1003}
    assert ids(client.get("/v1/jobs", params={"company": "acme"})) == [1001]
    assert ids(client.get("/v1/jobs", params={"company": "beta"})) == [1002]
    assert ids(client.get("/v1/jobs", params={"company": "501"})) == [1001]


def test_search_sorting_and_pagination(client, seeded):
    newest = client.get("/v1/jobs", params={"sort": "newest"}).json()
    assert newest["total"] == 3
    assert newest["data"][-1]["job_id"] == 1003

    page1 = client.get("/v1/jobs", params={"limit": 1}).json()
    assert page1["total"] == 3
    assert page1["limit"] == 1
    assert page1["page"] == 1
    assert len(page1["data"]) == 1
    assert page1["data"][0]["job_id"] == 1001

    page2 = client.get("/v1/jobs", params={"limit": 1, "page": 2}).json()
    assert page2["page"] == 2
    assert page2["data"][0]["job_id"] == 1002

    offset_page = client.get("/v1/jobs", params={"limit": 1, "offset": 2}).json()
    assert offset_page["page"] == 3
    assert offset_page["data"][0]["job_id"] == 1003

    bad = client.get("/v1/jobs", params={"limit": 100})
    assert bad.status_code == 422
    assert bad.json()["error"]["code"] == "validation_error"


def test_search_special_characters_do_not_error(client, seeded):
    for query in ["c++", "data-engineer!!!", "'", '"', "senior (python)"]:
        res = client.get("/v1/jobs", params={"q": query})
        assert res.status_code == 200, query


def test_get_job(client, seeded):
    res = client.get("/v1/jobs/1001")
    assert res.status_code == 200
    job = res.json()
    assert job["title"] == "Senior Data Engineer"
    assert job["company_name"] == "Acme Analytics"
    assert job["job_functions"] == ["Engineering"]
    assert job["industries"] == ["Software"]
    assert job["description"] == "Build data pipelines with Python, SQL and Spark."
    assert job["salary_raw"] == "$150,000 - $180,000 per year"
    assert job["applicant_count"] == 40
    assert job["dedupe_hash"] == "h1"

    missing = client.get("/v1/jobs/9999")
    assert missing.status_code == 404
    assert missing.json() == {"error": {"code": "job_not_found", "message": "job 9999 not found"}}


def test_companies(client, seeded):
    res = client.get("/v1/companies")
    assert res.status_code == 200
    payload = res.json()
    assert payload["total"] == 2
    assert payload["data"][0]["slug"] == "acme-analytics"
    assert payload["data"][0]["open_jobs"] == 1
    assert payload["data"][0]["logo_url"] == "https://img.test/acme.png"

    filtered = client.get("/v1/companies", params={"q": "beta"}).json()
    assert filtered["total"] == 1
    assert filtered["data"][0]["name"] == "Beta GmbH"

    detail = client.get("/v1/companies/acme-analytics")
    assert detail.status_code == 200
    body = detail.json()
    assert body["company"]["slug"] == "acme-analytics"
    assert [j["job_id"] for j in body["jobs"]] == [1001]

    by_id = client.get("/v1/companies/501").json()
    assert by_id["company"]["slug"] == "acme-analytics"

    by_name = client.get("/v1/companies/Beta GmbH").json()
    assert by_name["company"]["slug"] == "beta-gmbh"

    missing = client.get("/v1/companies/nope")
    assert missing.status_code == 404
    assert missing.json()["error"]["code"] == "company_not_found"


def test_leads(client, seeded):
    created = client.post("/v1/leads", json={"job_id": 1001, "list_name": "Q1", "note": "call back"})
    assert created.status_code == 201
    lead = created.json()
    assert lead["list_name"] == "Q1"
    assert lead["title"] == "Senior Data Engineer"
    assert lead["note"] == "call back"

    again = client.post("/v1/leads", json={"job_id": 1001, "list_name": "Q1", "note": "updated"})
    assert again.status_code == 201
    assert again.json()["id"] == lead["id"]
    assert again.json()["note"] == "updated"

    default = client.post("/v1/leads", json={"job_id": 1002})
    assert default.status_code == 201
    assert default.json()["list_name"] == "default"

    lists = client.get("/v1/lead-lists").json()["data"]
    names = {row["name"]: row["lead_count"] for row in lists}
    assert names["Q1"] == 1
    assert names["default"] == 1

    vip = client.post("/v1/lead-lists", json={"name": "VIP"})
    assert vip.status_code == 201
    assert vip.json()["name"] == "VIP"

    q1 = client.get("/v1/leads", params={"list_name": "Q1"}).json()
    assert q1["total"] == 1
    assert q1["data"][0]["job_id"] == 1001

    leads_by_vip = client.post("/v1/leads", json={"job_id": 1003, "list_id": vip.json()["id"]})
    assert leads_by_vip.status_code == 201
    assert leads_by_vip.json()["list_name"] == "VIP"

    assert client.get("/v1/leads").json()["total"] == 3

    missing_job = client.post("/v1/leads", json={"job_id": 9999})
    assert missing_job.status_code == 404
    missing_list = client.post("/v1/leads", json={"job_id": 1001, "list_id": 777})
    assert missing_list.status_code == 404
    assert missing_list.json()["error"]["code"] == "list_not_found"


def test_watchlists(client):
    bad = client.post("/v1/watchlists", json={"name": "", "keywords": "x"})
    assert bad.status_code == 422
    bad_filter = client.post(
        "/v1/watchlists", json={"name": "W", "keywords": "data", "filters": {"posted": "1y"}}
    )
    assert bad_filter.status_code == 422
    assert bad_filter.json()["error"]["code"] == "validation_error"

    created = client.post(
        "/v1/watchlists",
        json={
            "name": "Data US",
            "keywords": "data engineer",
            "location": "United States",
            "filters": {"posted": "7d", "employment": "Full-Time", "workplace": "Remote", "easy_apply": True},
        },
    )
    assert created.status_code == 201
    wl = created.json()
    assert wl["filters"] == {
        "posted": "7d",
        "employment": "full-time",
        "workplace": "remote",
        "easy_apply": True,
    }
    assert wl["active"] is True

    listed = client.get("/v1/watchlists").json()["data"]
    assert len(listed) == 1
    assert listed[0]["id"] == wl["id"]

    assert client.get(f"/v1/watchlists/{wl['id']}").json()["name"] == "Data US"

    patched = client.patch(f"/v1/watchlists/{wl['id']}", json={"active": False})
    assert patched.status_code == 200
    assert patched.json()["active"] is False

    run = client.post(f"/v1/watchlists/{wl['id']}/run")
    assert run.status_code == 200
    summary = run.json()
    assert summary["errors"] == ["watchlist inactive"]
    assert summary["cards"] == 0

    missing = client.post("/v1/watchlists/999/run")
    assert missing.status_code == 404
    assert missing.json()["error"]["code"] == "watchlist_not_found"

    default_location = client.post("/v1/watchlists", json={"name": "Any", "keywords": "engineer"})
    assert default_location.json()["location"] == "Worldwide"

    deleted = client.delete(f"/v1/watchlists/{wl['id']}")
    assert deleted.status_code == 200
    assert client.get(f"/v1/watchlists/{wl['id']}").status_code == 404


def test_stats_quality_runs(client, seeded):
    stats = client.get("/v1/stats").json()
    assert stats["total_jobs"] == 4
    assert stats["active_jobs"] == 3
    assert stats["closed_jobs"] == 1
    assert stats["companies"] == 2
    assert stats["salary_share"] == 33.3
    assert stats["top_skills"][0] == {"skill": "Python", "jobs": 2}
    countries = {row["country_code"]: row["jobs"] for row in stats["by_country"]}
    assert countries == {"US": 1, "DE": 1, "GB": 1}
    assert stats["fill"]["title"] == 100.0
    assert stats["fill"]["salary_min"] == 25.0
    assert stats["last_run"] is None

    empty_quality = client.get("/v1/quality").json()
    assert empty_quality["latest"] is None
    assert empty_quality["history"] == []

    from app.service.quality import snapshot_quality

    with db() as conn:
        snapshot_quality(conn)
        conn.execute(
            "INSERT INTO collector_runs (watchlist_id, started_at, finished_at, pages, cards, new_jobs, errors) "
            "VALUES (1, ?, ?, 2, 10, 5, ?)",
            (iso(datetime.now(timezone.utc)), iso(datetime.now(timezone.utc)), json.dumps([])),
        )

    quality = client.get("/v1/quality").json()
    assert quality["latest"]["total_jobs"] == 4
    assert quality["latest"]["fill"]["description"] == 100.0
    assert len(quality["history"]) == 1

    stats2 = client.get("/v1/stats").json()
    assert stats2["last_run"]["cards"] == 10
    assert stats2["last_run"]["errors"] == []

    runs = client.get("/v1/runs").json()["data"]
    assert len(runs) == 1
    assert runs[0]["new_jobs"] == 5


def test_export_formats(client, seeded):
    day = datetime.now(timezone.utc).strftime("%Y-%m-%d")
    parquet_res = client.get("/v1/export", params={"format": "parquet", "day": day})
    assert parquet_res.status_code == 200
    assert parquet_res.content[:4] == b"PAR1"
    day_dir = settings.days_dir / f"day={day}"
    manifest = json.loads((day_dir / "manifest.json").read_text())
    assert manifest["rows"] == 4
    parquet_file = day_dir / "jobs.parquet"
    digest = hashlib.sha256(parquet_file.read_bytes()).hexdigest()
    assert manifest["files"]["jobs.parquet"]["sha256"] == digest
    assert "job_id" in manifest["columns"]

    con = duckdb.connect()
    try:
        count = con.execute(f"SELECT COUNT(*) FROM read_parquet('{parquet_file}')").fetchone()[0]
        title = con.execute(
            f"SELECT title FROM read_parquet('{parquet_file}') WHERE job_id = 1001"
        ).fetchone()[0]
    finally:
        con.close()
    assert count == 4
    assert title == "Senior Data Engineer"

    jsonl_res = client.get("/v1/export", params={"format": "jsonl", "day": day})
    assert jsonl_res.status_code == 200
    lines = [json.loads(line) for line in jsonl_res.text.splitlines() if line.strip()]
    assert len(lines) == 4
    assert {row["job_id"] for row in lines} == {1001, 1002, 1003, 1004}

    csv_res = client.get("/v1/export", params={"format": "csv", "day": day})
    assert csv_res.status_code == 200
    csv_lines = csv_res.text.splitlines()
    assert csv_lines[0].startswith("job_id,title,")
    assert len(csv_lines) == 5

    assert client.get("/v1/export", params={"format": "xml"}).status_code == 422
    bad_day = client.get("/v1/export", params={"format": "jsonl", "day": "19-12-2026"})
    assert bad_day.status_code == 422
    assert bad_day.json()["error"]["code"] == "validation_error"


def test_export_empty_db(client):
    res = client.get("/v1/export", params={"format": "parquet", "day": "2026-01-01"})
    assert res.status_code == 200
    assert res.content[:4] == b"PAR1"
    parquet_file = settings.days_dir / "day=2026-01-01" / "jobs.parquet"
    con = duckdb.connect()
    try:
        count = con.execute(f"SELECT COUNT(*) FROM read_parquet('{parquet_file}')").fetchone()[0]
        columns = [
            row[0]
            for row in con.execute(f"DESCRIBE SELECT * FROM read_parquet('{parquet_file}')").fetchall()
        ]
    finally:
        con.close()
    assert count == 0
    columns = [name for name in columns if name != "day"]
    assert len(columns) == 30
    assert "job_id" in columns
    assert "salary_annual_usd_min" not in columns
    assert "posted_at_precision" in columns
    assert "description_html" in columns


def test_ai_not_configured_and_validation(client, monkeypatch):
    monkeypatch.setattr(settings, "ollama_url", None)
    monkeypatch.setattr(settings, "llm_base_url", None)
    res = client.post("/v1/ai/score", json={"records": [{"title": "Data Engineer"}]})
    assert res.status_code == 503
    assert res.json()["error"]["code"] == "ai_not_configured"

    empty = client.post("/v1/ai/score", json={"records": []})
    assert empty.status_code == 422
    assert empty.json()["error"]["code"] == "validation_error"


class FakeResponse:
    def __init__(self, payload: dict):
        self._payload = payload

    def raise_for_status(self):
        return None

    def json(self):
        return self._payload


def test_ai_with_ollama(client, monkeypatch):
    monkeypatch.setattr(settings, "ollama_url", "http://ollama.test")
    monkeypatch.setattr(settings, "llm_base_url", None)
    calls: list[tuple[str, dict]] = []

    def fake_post(url, json=None, headers=None, timeout=None):
        calls.append((url, json))
        content = '```json\n{"results":[{"index":0,"score":88,"reason":"strong fit"}]}\n```'
        return FakeResponse({"message": {"content": content}})

    monkeypatch.setattr("app.service.ai.httpx.post", fake_post)
    res = client.post("/v1/ai/score", json={"records": [{"title": "Data Engineer"}], "instruction": "fit"})
    assert res.status_code == 200
    body = res.json()
    assert body["results"][0]["score"] == 88
    assert body["model"] == "qwen3:8b"
    assert calls[0][0] == "http://ollama.test/api/chat"
    assert calls[0][1]["format"] == "json"
    assert calls[0][1]["stream"] is False

    too_many = client.post("/v1/ai/score", json={"records": [{"i": i} for i in range(26)]})
    assert too_many.status_code == 422
    assert len(calls) == 1

    def bad_post(url, json=None, headers=None, timeout=None):
        return FakeResponse({"message": {"content": "not json at all"}})

    monkeypatch.setattr("app.service.ai.httpx.post", bad_post)
    bad = client.post("/v1/ai/classify", json={"records": [{"title": "x"}]})
    assert bad.status_code == 502
    assert bad.json()["error"]["code"] == "ai_bad_response"


def test_ai_with_openai_compatible(client, monkeypatch):
    monkeypatch.setattr(settings, "ollama_url", None)
    monkeypatch.setattr(settings, "llm_base_url", "http://llm.test/v1")
    monkeypatch.setattr(settings, "llm_api_key", "secret-key")
    monkeypatch.setattr(settings, "llm_model", "gpt-test")
    captured: dict = {}

    def fake_post(url, json=None, headers=None, timeout=None):
        captured["url"] = url
        captured["headers"] = headers
        captured["payload"] = json
        return FakeResponse({"choices": [{"message": {"content": '{"content":"Hello outreach"}'}}]})

    monkeypatch.setattr("app.service.ai.httpx.post", fake_post)
    res = client.post("/v1/ai/write", json={"records": [{"title": "Data Engineer"}], "instruction": "outreach"})
    assert res.status_code == 200
    assert res.json()["content"] == "Hello outreach"
    assert captured["url"] == "http://llm.test/v1/chat/completions"
    assert captured["headers"]["Authorization"] == "Bearer secret-key"
    assert captured["payload"]["model"] == "gpt-test"
    assert captured["payload"]["response_format"] == {"type": "json_object"}


def test_auth_required(client, seeded, monkeypatch):
    monkeypatch.setattr(settings, "auth_required", True)
    assert client.get("/health").status_code == 200
    assert client.get("/v1/jobs").status_code == 401
    unauthorized = client.get("/v1/jobs").json()
    assert unauthorized["error"]["code"] == "unauthorized"

    bearer = client.get("/v1/jobs", headers={"Authorization": "Bearer lf_local"})
    assert bearer.status_code == 200
    api_key = client.get("/v1/jobs", headers={"X-Api-Key": "lf_local"})
    assert api_key.status_code == 200
    wrong = client.get("/v1/jobs", headers={"Authorization": "Bearer nope"})
    assert wrong.status_code == 401

    insert_row("api_keys", {"key": "sk-test-123", "name": "test", "created_at": iso(datetime.now(timezone.utc))})
    stored = client.get("/v1/jobs", headers={"Authorization": "Bearer sk-test-123"})
    assert stored.status_code == 200
