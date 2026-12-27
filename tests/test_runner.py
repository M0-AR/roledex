import json

import httpx

from app.collector.detail import DETAIL_URL
from app.collector.http import GuestClient
from app.collector.runner import recover_job, run_watchlist
from app.collector.search import SEARCH_URL
from app.db import db, now_iso
from app.service import provenance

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


def wrap(cards):
    return "<ul>" + "".join(cards) + "</ul>"


def card(job_id, title):
    return CARD.format(job_id=job_id, title=title)


def detail_html(title, description):
    posting = {
        "@context": "https://schema.org",
        "@type": "JobPosting",
        "title": title,
        "description": f"<p>{description}</p>",
        "datePosted": "2026-12-10T09:00:00.000Z",
        "employmentType": "FULL_TIME",
        "hiringOrganization": {"name": "Acme Corp", "sameAs": "https://www.linkedin.com/company/acme-corp"},
        "jobLocation": {
            "address": {"addressLocality": "Austin", "addressRegion": "TX", "addressCountry": "US"}
        },
    }
    return (
        f'<script type="application/ld+json">{json.dumps(posting)}</script>'
        '<div class="description__job-criteria-item">'
        '<h3 class="description__job-criteria-subheader">Seniority level</h3>'
        '<span class="description__job-criteria-text">Mid-Senior level</span></div>'
    )


def add_watchlist(conn, keywords="data engineer", filters=None, active=1):
    cur = conn.execute(
        "INSERT INTO watchlists (name, keywords, location, filters_json, active, created_at) "
        "VALUES (?, ?, ?, ?, ?, ?)",
        ("Test", keywords, "Austin, TX", json.dumps(filters or {}), active, now_iso()),
    )
    return cur.lastrowid


def set_page_size(conn, page_size=10):
    conn.execute(
        "INSERT INTO collector_state (key, value) VALUES ('page_size', ?) "
        "ON CONFLICT(key) DO UPDATE SET value = excluded.value",
        (str(page_size),),
    )


def make_handler(state):
    def handler(request: httpx.Request) -> httpx.Response:
        path = request.url.path
        if path.endswith("/seeMoreJobPostings/search"):
            if state.get("search_status"):
                return httpx.Response(state["search_status"], text="blocked")
            start = int(request.url.params.get("start", 0))
            return httpx.Response(200, text=wrap(state["pages"].get(start, [])))
        if "/jobs-guest/jobs/api/jobPosting/" in path:
            if state.get("detail_status"):
                return httpx.Response(state["detail_status"], text="blocked")
            job_id = int(path.rsplit("/", 1)[-1])
            spec = state["details"].get(job_id)
            if spec is None:
                return httpx.Response(404)
            return httpx.Response(200, text=spec)
        return httpx.Response(404)

    return handler


def make_client(state):
    return GuestClient(
        delay_min=0, delay_max=0, robots_policy="off",
        transport=httpx.MockTransport(make_handler(state)), backoff_base=0, max_attempts=1,
    )


def test_run_watchlist_end_to_end(fresh_db):
    state = {
        "pages": {0: [card(1001, "Backend Engineer"), card(1002, "Data Analyst")]},
        "details": {
            1001: detail_html(
                "Backend Engineer",
                "Build pipelines with Python and Docker. The base pay range is $140,000 - $170,000 per year. "
                "Contact jobs@acme.com.",
            ),
            1002: None,
        },
    }
    with db() as conn:
        wl_id = add_watchlist(conn)
        set_page_size(conn)

    with make_client(state) as client:
        summary = run_watchlist(wl_id, client=client)

    assert summary["errors"] == []
    assert summary["pages"] == 1
    assert summary["cards"] == 2
    assert summary["new_jobs"] == 2
    assert summary["updated_jobs"] == 0
    assert summary["detail_ok"] == 1
    assert summary["detail_closed"] == 1
    assert summary["page_size"] == 10
    assert summary["status"]["2xx"] == 2
    assert summary["status"]["other"] == 1

    with db() as conn:
        job = dict(conn.execute("SELECT * FROM jobs WHERE job_id = 1001").fetchone())
        assert job["title"] == "Backend Engineer"
        assert job["detail_status"] == "full"
        assert job["posted_at"] == "2026-12-10"
        assert job["posted_at_exact"] == "2026-12-10T09:00:00.000Z"
        assert job["salary_source"] == "description"
        assert job["salary_min"] == 140000.0
        assert job["salary_max"] == 170000.0
        assert job["salary_annual_usd_max"] == 170000.0
        assert "[redacted-email]" in job["description"]
        assert "jobs@acme.com" not in job["description"]
        assert "Python" in json.loads(job["skills"])
        assert "Docker" in json.loads(job["skills"])
        assert job["country_code"] == "US"
        assert job["workplace_type"] == "hybrid"
        assert job["quality_score"] > 0.5
        assert job["dedupe_hash"]
        assert job["repost_of"] is None
        assert job["closed_at"] is None

        closed = dict(conn.execute("SELECT * FROM jobs WHERE job_id = 1002").fetchone())
        assert closed["detail_status"] == "closed"
        assert closed["closed_at"] is not None
        assert closed["description"] is None
        assert closed["detail_fetched_at"] is not None

        company = conn.execute("SELECT * FROM companies WHERE slug = 'acme-corp'").fetchone()
        assert company["name"] == "Acme Corp"
        assert company["logo_url"] == "https://media.licdn.com/logo-1001.png"

        run = conn.execute("SELECT * FROM collector_runs").fetchone()
        assert run["watchlist_id"] == wl_id
        assert run["pages"] == 1
        assert run["cards"] == 2
        assert run["new_jobs"] == 2
        assert run["detail_ok"] == 1
        assert run["detail_closed"] == 1
        assert run["status_2xx"] == 2
        assert run["errors"] is None

        wl = conn.execute("SELECT * FROM watchlists WHERE id = ?", (wl_id,)).fetchone()
        assert wl["last_run_at"] is not None

        q = conn.execute("SELECT * FROM quality_daily").fetchone()
        assert q["total_jobs"] == 2
        assert q["new_jobs"] == 2
        assert q["closed_jobs"] == 1
        fill = json.loads(q["fill_json"])
        assert fill["title"] == 100.0
        assert fill["description"] == 50.0

        full_prov = provenance.get_provenance(1001, conn)
        assert full_prov["source_kind"] == "search"
        assert full_prov["source_endpoint"] == SEARCH_URL
        assert full_prov["extraction_method"] == "card_html"
        assert full_prov["detail_source"] == "detail"
        assert full_prov["detail_endpoint"] == DETAIL_URL.format(job_id=1001)
        assert full_prov["detail_extraction_method"] == "jsonld"
        assert full_prov["confidence"] == 0.95
        assert full_prov["confidence_label"] == "high"
        assert full_prov["detail_confidence"] == 0.95
        assert full_prov["first_observed_at"]
        assert full_prov["last_observed_at"]
        assert full_prov["detail_observed_at"]

        closed_prov = provenance.get_provenance(1002, conn)
        assert closed_prov["source_kind"] == "search"
        assert closed_prov["extraction_method"] == "card_html"
        assert closed_prov["detail_source"] is None
        assert closed_prov["detail_endpoint"] is None
        assert closed_prov["confidence"] == 0.5
        assert closed_prov["detail_confidence"] is None


def test_run_watchlist_reopen_and_repost(fresh_db):
    state = {
        "pages": {0: [card(1001, "Backend Engineer"), card(1002, "Data Analyst")]},
        "details": {1001: detail_html("Backend Engineer", "Python role."), 1002: None},
    }
    with db() as conn:
        wl_id = add_watchlist(conn)
        set_page_size(conn)

    with make_client(state) as client:
        first = run_watchlist(wl_id, client=client)
    assert first["new_jobs"] == 2

    state["pages"] = {0: [card(1002, "Data Analyst"), card(1003, "Data Analyst")]}
    state["details"] = {
        1002: None,
        1003: detail_html("Data Analyst", "Excel and SQL. Salary $80,000 - $100,000 per year."),
    }
    with make_client(state) as client:
        second = run_watchlist(wl_id, client=client)

    assert second["errors"] == []
    assert second["new_jobs"] == 1
    assert second["updated_jobs"] == 1
    assert second["detail_ok"] == 1
    assert second["detail_closed"] == 1

    with db() as conn:
        new_job = dict(conn.execute("SELECT * FROM jobs WHERE job_id = 1003").fetchone())
        old_job = dict(conn.execute("SELECT * FROM jobs WHERE job_id = 1002").fetchone())
        assert new_job["repost_of"] == 1002
        assert new_job["dedupe_hash"] == old_job["dedupe_hash"]
        assert new_job["salary_min"] == 80000.0
        assert new_job["salary_max"] == 100000.0
        assert old_job["closed_at"] is not None


def test_run_watchlist_blocked_search(fresh_db):
    state = {"pages": {}, "details": {}, "search_status": 403}
    with db() as conn:
        wl_id = add_watchlist(conn)
        set_page_size(conn)

    with make_client(state) as client:
        summary = run_watchlist(wl_id, client=client)

    assert summary["cards"] == 0
    assert summary["detail_ok"] == 0
    assert summary["errors"] and summary["errors"][0].startswith("blocked:")
    assert summary["status"]["403"] == 1

    with db() as conn:
        run = conn.execute("SELECT * FROM collector_runs").fetchone()
        assert run["watchlist_id"] == wl_id
        assert run["status_403"] == 1
        assert run["cards"] == 0
        assert "blocked" in run["errors"]


def test_run_watchlist_blocked_detail_keeps_cards(fresh_db):
    state = {
        "pages": {0: [card(1001, "Backend Engineer")]},
        "details": {},
        "detail_status": 403,
    }
    with db() as conn:
        wl_id = add_watchlist(conn)
        set_page_size(conn)

    with make_client(state) as client:
        summary = run_watchlist(wl_id, client=client)

    assert summary["cards"] == 1
    assert summary["new_jobs"] == 1
    assert summary["detail_ok"] == 0
    assert summary["errors"] and summary["errors"][0].startswith("blocked:")

    with db() as conn:
        job = conn.execute("SELECT * FROM jobs WHERE job_id = 1001").fetchone()
        assert job["detail_status"] == "card"
        assert job["title"] == "Backend Engineer"


def test_run_watchlist_probes_page_size_when_missing(fresh_db):
    state = {
        "pages": {0: [card(1001, "Backend Engineer")]},
        "details": {1001: detail_html("Backend Engineer", "Python role.")},
    }
    with db() as conn:
        wl_id = add_watchlist(conn)

    with make_client(state) as client:
        summary = run_watchlist(wl_id, client=client)

    assert summary["page_size"] == 10
    assert summary["cards"] == 1
    assert summary["detail_ok"] == 1
    assert summary["status"]["2xx"] == 3

    with db() as conn:
        row = conn.execute("SELECT value FROM collector_state WHERE key = 'page_size'").fetchone()
        assert row["value"] == "10"


def test_run_watchlist_missing_and_inactive(fresh_db):
    state = {"pages": {}, "details": {}}
    with make_client(state) as client:
        try:
            run_watchlist(999, client=client)
            raise AssertionError("expected ValueError")
        except ValueError:
            pass

    with db() as conn:
        wl_id = add_watchlist(conn, active=0)
    with make_client(state) as client:
        summary = run_watchlist(wl_id, client=client)
    assert summary["errors"] == ["watchlist inactive"]
    with db() as conn:
        assert conn.execute("SELECT COUNT(*) FROM collector_runs").fetchone()[0] == 0


def test_run_watchlist_no_cards(fresh_db):
    state = {"pages": {}, "details": {}}
    with db() as conn:
        wl_id = add_watchlist(conn)
        set_page_size(conn)
    with make_client(state) as client:
        summary = run_watchlist(wl_id, client=client)
    assert summary["pages"] == 0
    assert summary["cards"] == 0
    assert summary["errors"] == []
    with db() as conn:
        run = conn.execute("SELECT * FROM collector_runs").fetchone()
        assert run["pages"] == 0


def test_recover_job_by_id_insert_refresh_close_and_reopen(fresh_db):
    description = (
        "Build pipelines with Python and Docker. The base pay range is "
        "$140,000 - $170,000 per year. Contact jobs@acme.com."
    )
    state = {"pages": {}, "details": {5555: detail_html("Staff Data Engineer", description)}}
    with make_client(state) as client:
        created = recover_job(5555, client=client)
        again = recover_job(5555, client=client)

    assert created == {
        "job_id": 5555,
        "status": "ok",
        "created": True,
        "title": "Staff Data Engineer",
        "company_slug": "acme-corp",
    }
    assert again["status"] == "ok" and again["created"] is False
    with db() as conn:
        row = dict(conn.execute("SELECT * FROM jobs WHERE job_id = 5555").fetchone())
        assert row["source"] == "id"
        assert row["detail_status"] == "full"
        assert row["posted_at_precision"] == "exact"
        assert row["salary_min"] == 140000
        assert "[redacted-email]" in row["description"]
        assert row["dedupe_hash"] and row["title_id"] is not None
        assert row["quality_score"] is not None
        company = conn.execute("SELECT slug, name FROM companies WHERE slug = 'acme-corp'").fetchone()
        assert company["name"] == "Acme Corp"
        created_prov = provenance.get_provenance(5555, conn)
        assert created_prov["source_kind"] == "recovery"
        assert created_prov["source_endpoint"] == DETAIL_URL.format(job_id=5555)
        assert created_prov["extraction_method"] == "jsonld"
        assert created_prov["detail_source"] == "detail"
        assert created_prov["detail_extraction_method"] == "jsonld"
        assert created_prov["confidence"] == 0.95
        first_observed = created_prov["first_observed_at"]
        detail_observed = created_prov["detail_observed_at"]

    state["details"][5555] = None
    with make_client(state) as client:
        closed = recover_job(5555, client=client)
    assert closed == {"job_id": 5555, "status": "closed", "created": False}
    with db() as conn:
        row = conn.execute("SELECT closed_at, detail_status FROM jobs WHERE job_id = 5555").fetchone()
        assert row["closed_at"] is not None
        assert row["detail_status"] == "closed"
        closed_prov = provenance.get_provenance(5555, conn)
        assert closed_prov["detail_source"] == "detail"
        assert closed_prov["confidence"] == 0.95

    state["details"][5555] = detail_html("Staff Data Engineer", "Reopened Python role.")
    with make_client(state) as client:
        reopened = recover_job(5555, client=client)
        missing = recover_job(5556, client=client)
    assert reopened["status"] == "ok" and reopened["created"] is False
    assert missing == {"job_id": 5556, "status": "closed", "created": False}
    with db() as conn:
        row = conn.execute("SELECT closed_at, detail_status FROM jobs WHERE job_id = 5555").fetchone()
        assert row["closed_at"] is None
        assert row["detail_status"] == "full"
        assert conn.execute("SELECT COUNT(*) FROM jobs WHERE job_id = 5556").fetchone()[0] == 0
        reopened_prov = provenance.get_provenance(5555, conn)
        assert reopened_prov["source_kind"] == "recovery"
        assert reopened_prov["first_observed_at"] == first_observed
        assert reopened_prov["detail_observed_at"] >= detail_observed
        assert reopened_prov["confidence"] == 0.95
