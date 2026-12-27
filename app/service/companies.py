from typing import Any

from app.collector.normalize import COUNTRIES, parse_location
from app.db import db
from app.service.jobs import job_item_from_row

COMPANY_FIELDS = (
    "company_id",
    "slug",
    "name",
    "logo_url",
    "industry",
    "size_min",
    "size_max",
    "member_count",
    "hq",
    "website",
    "jobs_last_30_days",
    "linkedin_url",
    "description",
    "followers",
    "profile_fetched_at",
)


def _resolve_country(value: str) -> str:
    raw = value.strip()
    if len(raw) == 2:
        return raw.upper()
    return COUNTRIES.get(raw.lower(), raw.upper())


def _as_list(value: Any) -> list[str]:
    if value is None:
        return []
    if isinstance(value, (list, tuple, set)):
        return [str(v).strip() for v in value if str(v).strip()]
    return [part.strip() for part in str(value).split(",") if part.strip()]


def _company_country(row: dict[str, Any]) -> str | None:
    if row.get("hq_country"):
        return str(row["hq_country"]).upper()
    hq = row.get("hq")
    if not hq:
        return None
    hq = str(hq)
    if len(hq.strip()) == 2 and hq.strip().isalpha():
        return hq.strip().upper()
    loc = parse_location(hq)
    return loc.get("country_code")


def company_from_row(row: Any) -> dict[str, Any]:
    d = dict(row)
    slug = d.get("slug")
    item = {field: d.get(field) for field in COMPANY_FIELDS}
    item["id"] = d.get("company_id")
    if not item.get("linkedin_url") and slug:
        item["linkedin_url"] = f"https://www.linkedin.com/company/{slug}"
    item["size"] = {"min": d.get("size_min"), "max": d.get("size_max")}
    item["linkedin_members"] = d.get("member_count")
    city = None
    hq = d.get("hq")
    if hq:
        city = str(hq).split(",")[0].strip() or None
    item["headquarters"] = {"city": city, "country_code": _company_country(d)}
    item["open_jobs"] = d.get("open_jobs", 0)
    item["last_job_seen_at"] = d.get("last_job_seen_at")
    return item


def _all_companies() -> list[dict[str, Any]]:
    with db() as conn:
        rows = conn.execute(
            "SELECT c.*, "
            "(SELECT COUNT(*) FROM jobs j WHERE j.company_slug = c.slug AND j.closed_at IS NULL) AS open_jobs, "
            "(SELECT MAX(j.last_seen_at) FROM jobs j WHERE j.company_slug = c.slug) AS last_job_seen_at, "
            "COALESCE(c.linkedin_url, (SELECT lc.linkedin_url FROM linkedin_companies lc WHERE lc.company_id = c.company_id), '') AS linkedin_url, "
            "COALESCE(c.description, (SELECT lc.description FROM linkedin_companies lc WHERE lc.company_id = c.company_id)) AS description, "
            "COALESCE(c.followers, (SELECT lc.followers FROM linkedin_companies lc WHERE lc.company_id = c.company_id)) AS followers, "
            "COALESCE(c.profile_fetched_at, (SELECT lc.updated_at FROM linkedin_companies lc WHERE lc.company_id = c.company_id)) AS profile_fetched_at, "
            "(SELECT lc.hq_country FROM linkedin_companies lc WHERE lc.company_id = c.company_id) AS hq_country "
            "FROM companies c ORDER BY c.id"
        ).fetchall()
    return [dict(row) for row in rows]


def search_companies(
    q: str | None = None,
    industry: str | None = None,
    country: Any = None,
    size: int | None = None,
    hiring: bool = False,
    profiled: bool = False,
    limit: int = 25,
    offset: int = 0,
    page: int | None = None,
) -> dict[str, Any]:
    limit = max(1, min(int(limit or 25), 50))
    if page is not None:
        offset = (max(1, int(page)) - 1) * limit
    else:
        offset = (max(0, int(offset or 0)) // limit) * limit
    rows = _all_companies()
    needle = (q or "").strip().lower()
    if needle:
        rows = [
            r for r in rows
            if needle in (r.get("name") or "").lower() or needle in (r.get("slug") or "").lower()
        ]
    if industry and industry.strip():
        ind = industry.strip().lower()
        rows = [r for r in rows if ind in (r.get("industry") or "").lower()]
    countries = {_resolve_country(c) for c in _as_list(country)}
    if countries:
        rows = [r for r in rows if (_company_country(r) or "") in countries]
    if size is not None:
        minimum = int(size)
        rows = [
            r for r in rows
            if (r.get("size_max") or r.get("size_min") or 0) >= minimum
        ]
    if hiring:
        cutoff = None
        try:
            from datetime import datetime, timedelta, timezone

            cutoff = (datetime.now(timezone.utc) - timedelta(days=30)).isoformat(timespec="seconds").replace("+00:00", "Z")
        except Exception:
            cutoff = None
        rows = [
            r for r in rows
            if (r.get("open_jobs") or 0) > 0
            or (r.get("jobs_last_30_days") or 0) > 0
            or (cutoff and r.get("last_job_seen_at") and r["last_job_seen_at"] >= cutoff)
        ]
    if profiled:
        rows = [r for r in rows if r.get("profile_fetched_at")]
    rows.sort(key=lambda r: (-(r.get("open_jobs") or 0), (r.get("name") or "").lower()))
    total = len(rows)
    page_rows = rows[offset:offset + limit]
    return {
        "total": total,
        "page": offset // limit + 1,
        "limit": limit,
        "data": [company_from_row(row) for row in page_rows],
    }


def get_company(identifier: str | int) -> dict[str, Any] | None:
    text = str(identifier).strip()
    rows = _all_companies()
    match = None
    if text.isdigit():
        match = next((r for r in rows if r.get("company_id") == int(text)), None)
    if match is None:
        match = next((r for r in rows if r.get("slug") == text), None)
    if match is None:
        match = next((r for r in rows if (r.get("name") or "").lower() == text.lower()), None)
    if match is None:
        return None
    slug = match.get("slug")
    with db() as conn:
        if slug:
            job_rows = conn.execute(
                "SELECT * FROM jobs WHERE company_slug = ? AND closed_at IS NULL "
                "ORDER BY COALESCE(posted_at, '') DESC, job_id DESC LIMIT 25",
                (slug,),
            ).fetchall()
        else:
            name = match.get("name") or ""
            job_rows = conn.execute(
                "SELECT * FROM jobs WHERE lower(company_name) = lower(?) AND closed_at IS NULL "
                "ORDER BY COALESCE(posted_at, '') DESC, job_id DESC LIMIT 25",
                (name,),
            ).fetchall()
    item = company_from_row(match)
    return {"company": item, "jobs": [job_item_from_row(r) for r in job_rows]}
