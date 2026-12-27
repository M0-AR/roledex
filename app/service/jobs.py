import json
import re
import sqlite3
from datetime import datetime, timedelta, timezone
from typing import Any

from app.collector.normalize import COUNTRIES, SENIORITY_MAP, normalize_employment_type
from app.db import db
from app.service.canonical import (
    canonical_employment_type,
    canonical_seniority,
    posted_precision,
)
from app.service import provenance as provenance_service

POSTED_DELTAS = {"24h": 1, "3d": 3, "7d": 7, "30d": 30}
WORKPLACE_ALIASES = {"onsite": "on-site", "on_site": "on-site", "on site": "on-site"}
SENIORITY_ALIASES = {
    "intern": "Internship",
    "junior": "Entry level",
    "jr": "Entry level",
    "entry": "Entry level",
    "graduate": "Entry level",
    "mid": "Mid-Senior level",
    "middle": "Mid-Senior level",
    "mid-senior": "Mid-Senior level",
    "senior": "Mid-Senior level",
    "sr": "Mid-Senior level",
    "lead": "Mid-Senior level",
    "staff": "Mid-Senior level",
    "principal": "Mid-Senior level",
    "head": "Director",
    "vp": "Executive",
    "chief": "Executive",
}


def _load_list(value: Any) -> list[str]:
    if not value:
        return []
    if isinstance(value, list):
        return value
    try:
        parsed = json.loads(value)
        return parsed if isinstance(parsed, list) else []
    except (ValueError, TypeError):
        return []


def _to_bool(value: Any) -> bool | None:
    if value is None:
        return None
    return bool(value)


def job_item_from_row(row: Any) -> dict[str, Any]:
    d = dict(row)
    job_id = d["job_id"]
    salary_values = (d.get("salary_min"), d.get("salary_max"), d.get("salary_currency"), d.get("salary_period"))
    salary = None
    if any(v is not None for v in salary_values):
        salary = {
            "min": d.get("salary_min"),
            "max": d.get("salary_max"),
            "currency": d.get("salary_currency"),
            "period": d.get("salary_period"),
        }
    precision = posted_precision(d)
    source = (d.get("source") or "search").strip().lower()
    if source in {"id", "by_id", "recovered", "detail"}:
        source = "id"
    else:
        source = "search"
    return {
        "id": job_id,
        "job_id": job_id,
        "url": f"https://www.linkedin.com/jobs/view/{job_id}",
        "title": d.get("title"),
        "company": {
            "id": d.get("company_id"),
            "name": d.get("company_name"),
            "logo_url": d.get("company_logo_url"),
        },
        "company_id": d.get("company_id"),
        "company_name": d.get("company_name"),
        "company_slug": d.get("company_slug"),
        "company_logo_url": d.get("company_logo_url"),
        "location": d.get("location"),
        "city": d.get("city"),
        "region": d.get("region"),
        "country_code": d.get("country_code"),
        "workplace_type": d.get("workplace_type"),
        "seniority": canonical_seniority(d.get("seniority")),
        "employment_type": canonical_employment_type(d.get("employment_type")),
        "salary": salary,
        "salary_min": d.get("salary_min"),
        "salary_max": d.get("salary_max"),
        "salary_currency": d.get("salary_currency"),
        "salary_period": d.get("salary_period"),
        "salary_annual_usd_min": d.get("salary_annual_usd_min"),
        "salary_annual_usd_max": d.get("salary_annual_usd_max"),
        "posted_at": d.get("posted_at"),
        "posted_at_precision": precision,
        "posted_at_exact": d.get("posted_at_exact") if precision == "exact" else None,
        "first_seen_at": d.get("first_seen_at"),
        "last_seen_at": d.get("last_seen_at"),
        "fetched_at": d.get("fetched_at") or d.get("detail_fetched_at"),
        "closed_at": d.get("closed_at"),
        "easy_apply": _to_bool(d.get("easy_apply")),
        "applicant_count": d.get("applicant_count"),
        "applicant_count_capped": bool(d["applicant_count_capped"]) if d.get("applicant_count_capped") is not None else None,
        "applicant_count_early": bool(d["applicant_count_early"]) if d.get("applicant_count_early") is not None else None,
        "skills": _load_list(d.get("skills")),
        "quality_score": d.get("quality_score"),
        "repost_of": d.get("repost_of"),
        "detail_status": d.get("detail_status"),
        "source": source,
    }


def job_detail_from_row(
    row: Any,
    provenance: dict[str, Any] | None = None,
    *,
    include_provenance: bool = True,
) -> dict[str, Any]:
    d = dict(row)
    item = job_item_from_row(row)
    item.update(
        {
            "title_id": d.get("title_id"),
            "geo_id": d.get("geo_id"),
            "job_functions": _load_list(d.get("job_functions")),
            "industries": _load_list(d.get("industries")),
            "industry_ids": [
                int(v) if str(v).lstrip("-").isdigit() else v
                for v in _load_list(d.get("industry_ids"))
            ],
            "posted_at_exact": d.get("posted_at_exact"),
            "description": d.get("description"),
            "description_html": d.get("description_html"),
            "salary_raw": d.get("salary_raw"),
            "salary_source": d.get("salary_source"),
            "applicant_count_capped": d.get("applicant_count_capped"),
            "applicant_count_early": d.get("applicant_count_early"),
            "offsite_apply": _to_bool(d.get("offsite_apply")),
            "dedupe_hash": d.get("dedupe_hash"),
            "detail_fetched_at": d.get("detail_fetched_at"),
        }
    )
    if include_provenance:
        item["provenance"] = (
            provenance
            if provenance is not None
            else provenance_service.provenance_for_job_row(d)
        )
    return item


def fts_query(q: str) -> str | None:
    tokens = re.findall(r"[A-Za-z0-9_]+", q or "")
    if not tokens:
        return None
    return " AND ".join(f'"{token}"*' for token in tokens)


def _resolve_country(value: str) -> str:
    raw = value.strip()
    if len(raw) == 2:
        return raw.upper()
    mapped = COUNTRIES.get(raw.lower())
    return mapped or raw.upper()


def _as_list(value: Any) -> list[str]:
    if value is None:
        return []
    if isinstance(value, (list, tuple, set)):
        raw = [str(v) for v in value]
    else:
        raw = str(value).split(",")
    return [item.strip() for item in raw if item and str(item).strip()]


CANON_SENIORITY_LABEL = {
    "internship": "Internship", "entry": "Entry level", "associate": "Associate",
    "mid_senior": "Mid-Senior level", "director": "Director", "executive": "Executive",
    "not_applicable": "Not Applicable",
}
CANON_EMPLOYMENT_LABEL = {
    "full_time": "Full-time", "part_time": "Part-time", "contract": "Contract",
    "temporary": "Temporary", "internship": "Internship", "volunteer": "Volunteer",
    "other": "Other",
}


def _resolve_seniority(value: str) -> str:
    raw = value.strip()
    key = raw.lower()
    if key in SENIORITY_MAP:
        return SENIORITY_MAP[key]
    if key in CANON_SENIORITY_LABEL:
        return CANON_SENIORITY_LABEL[key]
    return SENIORITY_ALIASES.get(key, raw)


def _resolve_employment(value: str) -> str:
    raw = value.strip()
    key = raw.lower()
    if key in CANON_EMPLOYMENT_LABEL:
        return CANON_EMPLOYMENT_LABEL[key]
    return normalize_employment_type(raw) or raw


def _resolve_workplace(value: str) -> str:
    raw = value.strip().lower()
    return WORKPLACE_ALIASES.get(raw, raw)


def _parse_skills(value: Any) -> list[str]:
    if not value:
        return []
    if isinstance(value, str):
        return [s.strip() for s in value.split(",") if s.strip()]
    return [str(s).strip() for s in value if str(s).strip()]


def search_jobs(
    q: str | None = None,
    company: str | None = None,
    country: str | None = None,
    seniority: str | None = None,
    employment: str | None = None,
    workplace: str | None = None,
    posted: str | None = None,
    salary: bool = False,
    skills: Any = None,
    sort: str = "relevance",
    limit: int = 25,
    offset: int = 0,
    page: int | None = None,
    include_closed: bool = False,
    conn: Any = None,
) -> dict[str, Any]:
    limit = max(1, min(int(limit or 25), 50))
    if page is not None:
        page = max(1, int(page))
        offset = (page - 1) * limit
    else:
        offset = (max(0, int(offset or 0)) // limit) * limit

    clauses: list[str] = []
    clause_params: list[Any] = []
    if not include_closed:
        clauses.append("j.closed_at IS NULL")
    if company and company.strip():
        company_raw = company.strip()
        if company_raw.isdigit():
            clauses.append("j.company_id = ?")
            clause_params.append(int(company_raw))
        else:
            clauses.append("(lower(j.company_slug) = lower(?) OR lower(j.company_name) LIKE '%' || lower(?) || '%')")
            clause_params.extend([company_raw, company_raw])
    countries = [_resolve_country(c) for c in _as_list(country)]
    if countries:
        clauses.append("upper(j.country_code) IN (" + ", ".join(["?"] * len(countries)) + ")")
        clause_params.extend(countries)
    seniorities = [_resolve_seniority(s) for s in _as_list(seniority)]
    if seniorities:
        clauses.append("lower(j.seniority) IN (" + ", ".join(["lower(?)"] * len(seniorities)) + ")")
        clause_params.extend(seniorities)
    employments = [_resolve_employment(e) for e in _as_list(employment)]
    if employments:
        clauses.append("lower(j.employment_type) IN (" + ", ".join(["lower(?)"] * len(employments)) + ")")
        clause_params.extend(employments)
    workplaces = [_resolve_workplace(w) for w in _as_list(workplace)]
    if workplaces:
        clauses.append("lower(j.workplace_type) IN (" + ", ".join(["lower(?)"] * len(workplaces)) + ")")
        clause_params.extend(workplaces)
    if posted and str(posted).lower() in POSTED_DELTAS:
        delta = POSTED_DELTAS[str(posted).lower()]
        cutoff = (datetime.now(timezone.utc) - timedelta(days=delta)).strftime("%Y-%m-%d")
        clauses.append("j.posted_at >= ?")
        clause_params.append(cutoff)
    if salary:
        clauses.append("(j.salary_min IS NOT NULL OR j.salary_annual_usd_min IS NOT NULL)")
    for skill in _parse_skills(skills):
        clauses.append("lower(j.skills) LIKE '%\"' || lower(?) || '\"%'")
        clause_params.append(skill)

    sort_key = (sort or "relevance").lower()
    q_clean = (q or "").strip()
    fts_expr = fts_query(q_clean) if q_clean else None

    def build(use_fts: bool):
        where: list[str] = []
        params: list[Any] = []
        if use_fts and fts_expr:
            where.append("jobs_fts MATCH ?")
            params.append(fts_expr)
        where.extend(clauses)
        params.extend(clause_params)
        if not use_fts and q_clean:
            for token in re.findall(r"[A-Za-z0-9_]+", q_clean):
                like = f"%{token.lower()}%"
                where.append(
                    "(lower(j.title) LIKE ? OR lower(j.company_name) LIKE ? "
                    "OR lower(j.location) LIKE ? OR lower(j.description) LIKE ?)"
                )
                params.extend([like, like, like, like])
        source = "jobs_fts JOIN jobs j ON j.job_id = jobs_fts.rowid" if use_fts and fts_expr else "jobs j"
        where_sql = (" WHERE " + " AND ".join(where)) if where else ""
        if sort_key == "newest":
            order_sql = " ORDER BY COALESCE(j.posted_at, '') DESC, j.job_id DESC"
        elif use_fts and fts_expr:
            order_sql = " ORDER BY bm25(jobs_fts), COALESCE(j.posted_at, '') DESC, j.job_id DESC"
        else:
            order_sql = (
                " ORDER BY COALESCE(j.quality_score, 0) DESC, "
                "COALESCE(j.posted_at, '') DESC, j.job_id DESC"
            )
        return source, where_sql, order_sql, params

    def execute(connection: Any) -> tuple[int, list[Any]]:
        use_fts = bool(fts_expr)
        source, where_sql, order_sql, params = build(use_fts)
        try:
            total_count = connection.execute(
                f"SELECT COUNT(*) FROM {source}{where_sql}", params
            ).fetchone()[0]
            rows = connection.execute(
                f"SELECT j.* FROM {source}{where_sql}{order_sql} LIMIT ? OFFSET ?",
                (*params, limit, offset),
            ).fetchall()
        except sqlite3.OperationalError:
            if not use_fts:
                raise
            source, where_sql, order_sql, params = build(False)
            total_count = connection.execute(
                f"SELECT COUNT(*) FROM {source}{where_sql}", params
            ).fetchone()[0]
            rows = connection.execute(
                f"SELECT j.* FROM {source}{where_sql}{order_sql} LIMIT ? OFFSET ?",
                (*params, limit, offset),
            ).fetchall()
        return total_count, rows

    if conn is not None:
        total, rows = execute(conn)
    else:
        with db() as connection:
            total, rows = execute(connection)

    return {
        "total": total,
        "total_capped": False,
        "page": offset // limit + 1,
        "limit": limit,
        "data": [job_item_from_row(row) for row in rows],
    }


def get_job(job_id: int) -> dict[str, Any] | None:
    with db() as conn:
        row = conn.execute("SELECT * FROM jobs WHERE job_id = ?", (int(job_id),)).fetchone()
        if row is None:
            return None
        provenance = provenance_service.get_provenance(job_id, conn)
    if provenance is None:
        provenance = provenance_service.provenance_for_job_row(row)
    return job_detail_from_row(row, provenance)
