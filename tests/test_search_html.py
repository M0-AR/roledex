import httpx
import pytest

from app.collector.http import GuestClient
from app.collector.search import (
    SEARCH_URL,
    build_params,
    fetch_search_page,
    parse_search_html,
    probe_page_size,
)

CARD_TEMPLATE = """
<li>
  <div class="base-card" data-entity-urn="urn:li:jobPosting:{job_id}">
    <a class="hidden-nested-link" href="https://www.linkedin.com/company/{slug}?trk=public_jobs">Acme Corp</a>
    <img data-delayed-url="https://media.licdn.com/logo-{job_id}.png" src="data:image/gif;base64,R0lGOD">
    <h3 class="base-search-card__title">{title}</h3>
    <h4 class="base-search-card__subtitle">
      <a class="hidden-nested-link" href="https://www.linkedin.com/company/{slug}?trk=public_jobs">Acme Corp</a>
    </h4>
    <div class="job-search-card__location">{location}</div>
    <time class="job-search-card__listdate" datetime="2026-12-18">2 days ago</time>
    <a class="base-card__full-link" href="https://www.linkedin.com/jobs/view/x-{job_id}?trk=abc">x</a>
  </div>
</li>
"""


def make_card(job_id="4447868457", title="Senior Data\n Engineer", slug="acme-corp", location="Austin, TX (Hybrid)"):
    return CARD_TEMPLATE.format(job_id=job_id, title=title, slug=slug, location=location)


def wrap(cards):
    return "<ul>" + "".join(cards) + "</ul>"


def test_parse_search_card():
    cards = parse_search_html(wrap([make_card()]))
    assert len(cards) == 1
    card = cards[0]
    assert card["job_id"] == "4447868457"
    assert card["title"] == "Senior Data Engineer"
    assert card["company_name"] == "Acme Corp"
    assert card["company_slug"] == "acme-corp"
    assert card["company_logo_url"] == "https://media.licdn.com/logo-4447868457.png"
    assert card["location"] == "Austin, TX (Hybrid)"
    assert card["posted_at"] == "2026-12-18"


def test_parse_search_multiple_and_duplicates():
    cards = parse_search_html(wrap([make_card("1"), make_card("2"), make_card("1")]))
    assert [c["job_id"] for c in cards] == ["1", "2"]


def test_parse_search_fallback_to_url_id():
    html = (
        '<div class="base-card">'
        '<a class="base-card__full-link" href="https://www.linkedin.com/jobs/view/data-engineer-at-acme-999?trk=x">x</a>'
        '<h3 class="base-search-card__title">Data Engineer</h3>'
        "</div>"
    )
    cards = parse_search_html(html)
    assert len(cards) == 1
    assert cards[0]["job_id"] == "999"
    assert cards[0]["title"] == "Data Engineer"
    assert cards[0]["posted_at"] is None


def test_parse_search_empty_and_junk():
    assert parse_search_html("") == []
    assert parse_search_html("<html><body>No results</body></html>") == []


def test_build_params_filters():
    params = build_params(
        "data engineer", "Austin, TX", None,
        {"posted": "7d", "employment": "Full-time", "workplace": "remote", "easy_apply": True, "company_id": 123},
        20,
    )
    assert params["keywords"] == "data engineer"
    assert params["location"] == "Austin, TX"
    assert params["start"] == 20
    assert params["f_TPR"] == "r604800"
    assert params["f_JT"] == "F"
    assert params["f_WT"] == "2"
    assert params["f_E"] == "2"
    assert params["f_C"] == "123"


def test_build_params_geo_and_defaults():
    params = build_params("python", "London", "106248299", {}, 0)
    assert params["geoId"] == "106248299"
    assert "f_TPR" not in params
    assert "f_WT" not in params


def make_client(handler):
    return GuestClient(
        delay_min=0, delay_max=0, robots_policy="off",
        transport=httpx.MockTransport(handler), backoff_base=0, max_attempts=1,
    )


def test_fetch_search_page_uses_params():
    seen = {}

    def handler(request: httpx.Request) -> httpx.Response:
        seen["path"] = request.url.path
        seen["params"] = dict(request.url.params)
        return httpx.Response(200, text=wrap([make_card("42")]))

    with make_client(handler) as client:
        cards = fetch_search_page(client, "python", "NYC", None, {"posted": "24h"}, 0)
    assert seen["path"] == "/jobs-guest/jobs/api/seeMoreJobPostings/search"
    assert seen["params"]["keywords"] == "python"
    assert seen["params"]["f_TPR"] == "r86400"
    assert cards[0]["job_id"] == "42"


def test_probe_page_size_ten():
    def handler(request: httpx.Request) -> httpx.Response:
        start = int(request.url.params.get("start", 0))
        if start == 0:
            return httpx.Response(200, text=wrap([make_card(str(i)) for i in range(10)]))
        return httpx.Response(200, text=wrap([make_card(str(i)) for i in range(10, 13)]))

    with make_client(handler) as client:
        assert probe_page_size(client, "python", "NYC") == 10


def test_probe_page_size_twenty_five():
    def handler(request: httpx.Request) -> httpx.Response:
        start = int(request.url.params.get("start", 0))
        if start == 0:
            return httpx.Response(200, text=wrap([make_card(str(i)) for i in range(25)]))
        return httpx.Response(200, text=wrap([make_card(str(i)) for i in range(25)]))

    with make_client(handler) as client:
        assert probe_page_size(client, "python", "NYC") == 25


def test_probe_page_size_overlap_means_25():
    def handler(request: httpx.Request) -> httpx.Response:
        start = int(request.url.params.get("start", 0))
        if start == 0:
            return httpx.Response(200, text=wrap([make_card(str(i)) for i in range(10)]))
        return httpx.Response(200, text=wrap([make_card(str(i)) for i in range(5, 30)]))

    with make_client(handler) as client:
        assert probe_page_size(client, "python", "NYC") == 25


def test_probe_page_size_small_result_set():
    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(200, text=wrap([make_card("1"), make_card("2")]))

    with make_client(handler) as client:
        assert probe_page_size(client, "python", "NYC") == 10
