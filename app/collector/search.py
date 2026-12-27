import re
from typing import Any
from urllib.parse import unquote

from selectolax.lexbor import LexborHTMLParser

from app.collector.http import GuestClient

SEARCH_URL = "https://www.linkedin.com/jobs-guest/jobs/api/seeMoreJobPostings/search"

POSTED_MAP = {
    "24h": "r86400",
    "3d": "r259200",
    "7d": "r604800",
    "30d": "r2592000",
}
EMPLOYMENT_MAP = {
    "Full-time": "F",
    "Part-time": "P",
    "Contract": "C",
    "Temporary": "T",
    "Internship": "I",
    "Volunteer": "V",
}
WORKPLACE_MAP = {"on-site": "1", "remote": "2", "hybrid": "3"}

JOB_ID_IN_URL_RE = re.compile(r"/jobs/view/(?:[^?]*?-)?(\d+)")
COMPANY_SLUG_RE = re.compile(r"/company/([^/?#]+)")


def _clean(text: str | None) -> str | None:
    if not text:
        return None
    cleaned = re.sub(r"\s+", " ", text).strip()
    return cleaned or None


def parse_search_html(html: str) -> list[dict[str, Any]]:
    if not html or "base-card" not in html:
        return []
    tree = LexborHTMLParser(html)
    cards = tree.css("div.base-card")
    if not cards:
        cards = tree.css("div.base-search-card")
    seen: set[str] = set()
    out: list[dict[str, Any]] = []
    for card in cards:
        attrs = card.attrs or {}
        job_id: str | None = None
        urn = attrs.get("data-entity-urn") or ""
        if "jobPosting:" in urn:
            job_id = urn.rsplit(":", 1)[-1].strip()
        link_el = card.css_first("a.base-card__full-link")
        href = (link_el.attrs.get("href") or "") if link_el else ""
        if not job_id and href:
            match = JOB_ID_IN_URL_RE.search(href)
            if match:
                job_id = match.group(1)
        if not job_id or not job_id.isdigit() or job_id in seen:
            continue
        seen.add(job_id)

        title_el = card.css_first(".base-search-card__title")
        company_el = card.css_first(".base-search-card__subtitle")
        location_el = card.css_first(".job-search-card__location")
        time_el = card.css_first("time")

        posted = None
        if time_el is not None:
            posted = time_el.attrs.get("datetime") or _clean(time_el.text(separator=" "))

        logo = None
        img_el = card.css_first("img")
        if img_el is not None:
            logo = img_el.attrs.get("data-delayed-url") or img_el.attrs.get("src")
            if logo and logo.startswith("data:"):
                logo = img_el.attrs.get("data-delayed-url") or None

        company_slug = None
        company_link = card.css_first("a.hidden-nested-link")
        company_href = (company_link.attrs.get("href") or "") if company_link else ""
        match = COMPANY_SLUG_RE.search(company_href or href)
        if match:
            company_slug = unquote(match.group(1)).strip() or None

        out.append(
            {
                "job_id": job_id,
                "title": _clean(title_el.text(separator=" ")) if title_el else None,
                "company_name": _clean(company_el.text(separator=" ")) if company_el else None,
                "company_slug": company_slug,
                "company_logo_url": logo,
                "location": _clean(location_el.text(separator=" ")) if location_el else None,
                "posted_at": posted,
            }
        )
    return out


def build_params(
    keywords: str | None = None,
    location: str | None = None,
    geo_id: str | None = None,
    filters: dict[str, Any] | None = None,
    start: int = 0,
) -> dict[str, Any]:
    filters = filters or {}
    params: dict[str, Any] = {
        "keywords": (keywords or "").strip(),
        "location": (location or "").strip(),
        "start": int(start),
    }
    resolved_geo = geo_id or filters.get("geo_id")
    if resolved_geo:
        params["geoId"] = str(resolved_geo)
    posted = str(filters.get("posted") or "").lower()
    if posted in POSTED_MAP:
        params["f_TPR"] = POSTED_MAP[posted]
    employment = filters.get("employment")
    if employment in EMPLOYMENT_MAP:
        params["f_JT"] = EMPLOYMENT_MAP[employment]
    workplace = filters.get("workplace")
    if workplace in WORKPLACE_MAP:
        params["f_WT"] = WORKPLACE_MAP[workplace]
    if filters.get("easy_apply"):
        params["f_E"] = "2"
    if filters.get("company_id"):
        params["f_C"] = str(filters["company_id"])
    return params


def fetch_search_page(
    client: GuestClient,
    keywords: str | None = None,
    location: str | None = None,
    geo_id: str | None = None,
    filters: dict[str, Any] | None = None,
    start: int = 0,
) -> list[dict[str, Any]]:
    params = build_params(keywords, location, geo_id, filters, start)
    resp = client.get(SEARCH_URL, params=params)
    return parse_search_html(resp.text)


def probe_page_size(
    client: GuestClient,
    keywords: str | None = None,
    location: str | None = None,
    geo_id: str | None = None,
    filters: dict[str, Any] | None = None,
) -> int:
    first = fetch_search_page(client, keywords, location, geo_id, filters, 0)
    if len(first) > 10:
        return 25
    if len(first) < 10:
        return 10
    second = fetch_search_page(client, keywords, location, geo_id, filters, 10)
    first_ids = {card["job_id"] for card in first}
    if second and any(card["job_id"] in first_ids for card in second):
        return 25
    return 10
