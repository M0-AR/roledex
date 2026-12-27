import json

import httpx

from app.collector.detail import DETAIL_URL, VIEW_URL, fetch_detail, parse_detail_html
from app.collector.http import GuestClient

JSONLD_DETAIL = """
<html><body>
<script type="application/ld+json">
{
  "@context": "https://schema.org",
  "@type": "JobPosting",
  "title": "Backend Engineer",
  "description": "<p>The base pay range is $140,000 - $170,000.</p><p>Contact john@example.com</p>",
  "datePosted": "2026-12-10T09:00:00.000Z",
  "employmentType": "FULL_TIME",
  "hiringOrganization": {
    "@type": "Organization",
    "name": "Acme Corp",
    "sameAs": "https://www.linkedin.com/company/acme-corp",
    "logo": "https://media.licdn.com/logo.png"
  },
  "jobLocation": {
    "@type": "Place",
    "address": {"@type": "PostalAddress", "addressLocality": "Austin", "addressRegion": "TX", "addressCountry": "US"}
  },
  "baseSalary": {
    "@type": "MonetaryAmount",
    "currency": "USD",
    "value": {"@type": "QuantitativeValue", "minValue": 140000, "maxValue": 170000, "unitText": "YEAR"}
  }
}
</script>
<div class="description__job-criteria-item">
  <h3 class="description__job-criteria-subheader">Seniority level</h3>
  <span class="description__job-criteria-text description__job-criteria-text--criteria">Mid-Senior level</span>
</div>
<div class="description__job-criteria-item">
  <h3 class="description__job-criteria-subheader">Employment type</h3>
  <span class="description__job-criteria-text description__job-criteria-text--criteria">Full-time</span>
</div>
<div class="description__job-criteria-item">
  <h3 class="description__job-criteria-subheader">Job function</h3>
  <span class="description__job-criteria-text description__job-criteria-text--criteria">Engineering, Information Technology</span>
</div>
<div class="description__job-criteria-item">
  <h3 class="description__job-criteria-subheader">Industries</h3>
  <span class="description__job-criteria-text description__job-criteria-text--criteria">Software Development</span>
</div>
<span class="num-applicants__caption">Over 100 applicants</span>
<a href="https://www.linkedin.com/company/acme-corp" data-urn="urn:li:company:12345">Acme</a>
<button>Easy Apply</button>
</body></html>
"""

HTML_ONLY_DETAIL = """
<div class="top-card-layout">
  <h1 class="top-card-layout__title">Data Engineer</h1>
  <a class="topcard__org-name-link" href="https://www.linkedin.com/company/data-co?trk=x">Data &amp; Co</a>
  <span class="topcard__flavor--bullet">Berlin, Germany</span>
  <span class="posted-time-ago__text">2 weeks ago</span>
</div>
<div class="show-more-less-html__markup">
  <p>Build pipelines with <b>Python</b> and dbt.</p>
  <p>Salary: 80,000 - 95,000 EUR per year.</p>
</div>
<span class="salary compensation__salary">€80.000 - €95.000/Jahr</span>
<div class="description__job-criteria-item">
  <h3 class="description__job-criteria-subheader">Seniority level</h3>
  <span class="description__job-criteria-text">Not Applicable</span>
</div>
<div class="description__job-criteria-item">
  <h3 class="description__job-criteria-subheader">Employment type</h3>
  <span class="description__job-criteria-text">Contract</span>
</div>
<span class="num-applicants__caption">Be an early applicant</span>
<span>Apply on company website</span>
"""


def test_parse_jsonld_detail():
    out = parse_detail_html(JSONLD_DETAIL, 4447868457)
    assert out["job_id"] == 4447868457
    assert out["title"] == "Backend Engineer"
    assert "$140,000 - $170,000" in out["description_text"]
    assert "john@example.com" in out["description_text"]
    assert out["posted_at_exact"] == "2026-12-10T09:00:00.000Z"
    assert out["employment_type"] == "Full-time"
    assert out["company_name"] == "Acme Corp"
    assert out["company_slug"] == "acme-corp"
    assert out["company_logo_url"] == "https://media.licdn.com/logo.png"
    assert out["location"] == "Austin, TX, US"
    assert out["salary_min"] == 140000.0
    assert out["salary_max"] == 170000.0
    assert out["salary_currency"] == "USD"
    assert out["salary_period"] == "year"
    assert out["seniority"] == "Mid-Senior level"
    assert out["job_functions"] == ["Engineering", "Information Technology"]
    assert out["industries"] == ["Software Development"]
    assert out["applicant_count"] == 100
    assert out["applicant_count_capped"] == 1
    assert out["easy_apply"] == 1
    assert out["company_id"] == 12345
    assert out["detail_status"] == "full"
    assert out["_provenance"] == {
        "detail_source": "detail",
        "detail_endpoint": DETAIL_URL.format(job_id=4447868457),
        "detail_extraction_method": "jsonld",
        "extraction_method": "jsonld",
    }


def test_parse_html_only_detail():
    out = parse_detail_html(HTML_ONLY_DETAIL, 555)
    assert out["title"] == "Data Engineer"
    assert out["company_name"] == "Data & Co"
    assert out["company_slug"] == "data-co"
    assert out["location"] == "Berlin, Germany"
    assert out["posted_time_text"] == "2 weeks ago"
    assert "Python" in out["description_text"]
    assert out["description_html"].startswith("<p>")
    assert out["salary_raw"] == "€80.000 - €95.000/Jahr"
    assert out["seniority"] == "Not Applicable"
    assert out["employment_type"] == "Contract"
    assert out["applicant_count_early"] == 1
    assert out["offsite_apply"] == 1
    assert "easy_apply" not in out
    assert out["detail_status"] == "full"
    assert out["_provenance"]["detail_extraction_method"] == "html"
    assert out["_provenance"]["detail_endpoint"] == DETAIL_URL.format(job_id=555)


def test_parse_applicant_count_plain():
    html = '<span class="num-applicants__caption">42 applicants</span>'
    out = parse_detail_html(html, 1)
    assert out["applicant_count"] == 42
    assert out["applicant_count_capped"] == 0


def test_parse_jsonld_telecommute():
    html = (
        '<script type="application/ld+json">'
        + json.dumps(
            {
                "@type": "JobPosting",
                "title": "Remote Engineer",
                "jobLocationType": "TELECOMMUTE",
                "description": "<p>Remote role</p>",
            }
        )
        + "</script>"
    )
    out = parse_detail_html(html, 7)
    assert out["location"] == "Remote"
    assert out["workplace_type"] == "remote"
    assert out.get("salary_min") is None


def test_parse_empty_html():
    out = parse_detail_html("", 1)
    assert out == {}
    out = parse_detail_html("<html><body></body></html>", 1)
    assert out["detail_status"] == "minimal"


def make_client(handler):
    return GuestClient(
        delay_min=0, delay_max=0, robots_policy="off",
        transport=httpx.MockTransport(handler), backoff_base=0, max_attempts=1,
    )


def test_fetch_detail_closed_on_404():
    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(404, text="not found")

    with make_client(handler) as client:
        out = fetch_detail(client, 100)
    assert out["closed"] is True
    assert out["job_id"] == 100


def test_fetch_detail_closed_on_empty_200():
    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(200, text="")

    with make_client(handler) as client:
        out = fetch_detail(client, 100)
    assert out["closed"] is True


FRAGMENT_NO_DESC = """
<div class="top-card-layout">
  <h1 class="top-card-layout__title">Data Engineer</h1>
  <span class="topcard__flavor--bullet">Berlin, Germany</span>
</div>
<div class="description__job-criteria-item">
  <h3 class="description__job-criteria-subheader">Seniority level</h3>
  <span class="description__job-criteria-text">Not Applicable</span>
</div>
"""


def test_fetch_detail_view_fallback_when_description_missing():
    called = []

    def handler(request: httpx.Request) -> httpx.Response:
        called.append(str(request.url))
        if "/jobPosting/777" in str(request.url):
            return httpx.Response(200, text=FRAGMENT_NO_DESC)
        return httpx.Response(
            200,
            text=JSONLD_DETAIL.replace("Backend Engineer", "Data Engineer"),
        )

    with make_client(handler) as client:
        out = fetch_detail(client, 777)
    assert len(called) == 2
    assert called[0] == DETAIL_URL.format(job_id=777)
    assert called[1] == VIEW_URL.format(job_id=777)
    assert out["closed"] is False
    assert out["title"] == "Data Engineer"
    assert "base pay range" in out["description_text"]
    assert out["company_name"] == "Acme Corp"
    assert out["location"] == "Berlin, Germany"
    assert out["salary_min"] == 140000.0
    assert out["_provenance"]["detail_source"] == "view_fallback"
    assert out["_provenance"]["detail_endpoint"] == VIEW_URL.format(job_id=777)
    assert out["_provenance"]["detail_extraction_method"] == "jsonld"


def test_fetch_detail_complete_fragment_skips_view_even_if_not_applicable():
    called = []

    def handler(request: httpx.Request) -> httpx.Response:
        called.append(str(request.url))
        return httpx.Response(200, text=HTML_ONLY_DETAIL)

    with make_client(handler) as client:
        out = fetch_detail(client, 778)
    assert len(called) == 1
    assert out["closed"] is False
    assert out["seniority"] == "Not Applicable"
    assert "Python" in out["description_text"]


def test_fetch_detail_view_blocked_returns_partial():
    def handler(request: httpx.Request) -> httpx.Response:
        if "/jobPosting/779" in str(request.url):
            return httpx.Response(200, text=FRAGMENT_NO_DESC)
        return httpx.Response(403)

    with make_client(handler) as client:
        out = fetch_detail(client, 779)
    assert out["closed"] is False
    assert out["title"] == "Data Engineer"
    assert out["detail_status"] == "partial"


def test_fetch_detail_no_fallback_when_seniority_ok():
    called = []

    def handler(request: httpx.Request) -> httpx.Response:
        called.append(str(request.url))
        return httpx.Response(200, text=JSONLD_DETAIL)

    with make_client(handler) as client:
        out = fetch_detail(client, 888)
    assert len(called) == 1
    assert out["title"] == "Backend Engineer"
