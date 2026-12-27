import hashlib
import json
import re
from typing import Any

CANONICAL_COLUMNS: list[tuple[str, str]] = [
    ("job_id", "BIGINT"),
    ("title", "VARCHAR"),
    ("title_id", "BIGINT"),
    ("description_html", "VARCHAR"),
    ("source", "VARCHAR"),
    ("company_name", "VARCHAR"),
    ("company_id", "BIGINT"),
    ("company_slug", "VARCHAR"),
    ("location", "VARCHAR"),
    ("country_code", "VARCHAR"),
    ("geo_id", "BIGINT"),
    ("employment_type", "VARCHAR"),
    ("industries", "VARCHAR[]"),
    ("industry_ids", "BIGINT[]"),
    ("seniority", "VARCHAR"),
    ("job_functions", "VARCHAR[]"),
    ("salary_raw", "VARCHAR"),
    ("salary_min", "DOUBLE"),
    ("salary_max", "DOUBLE"),
    ("salary_currency", "VARCHAR"),
    ("salary_period", "VARCHAR"),
    ("applicant_count", "BIGINT"),
    ("applicant_count_capped", "BOOLEAN"),
    ("applicant_count_early", "BOOLEAN"),
    ("posted_at", "VARCHAR"),
    ("posted_at_precision", "VARCHAR"),
    ("first_seen_at", "VARCHAR"),
    ("last_seen_at", "VARCHAR"),
    ("fetched_at", "VARCHAR"),
    ("closed_at", "VARCHAR"),
]
CANONICAL_NAMES = [name for name, _ in CANONICAL_COLUMNS]

EMPLOYMENT_TYPES = {
    "full_time": "full_time",
    "full-time": "full_time",
    "fulltime": "full_time",
    "part_time": "part_time",
    "part-time": "part_time",
    "parttime": "part_time",
    "contract": "contract",
    "contractor": "contract",
    "freelance": "contract",
    "internship": "internship",
    "intern": "internship",
    "temporary": "temporary",
    "temp": "temporary",
    "volunteer": "volunteer",
    "other": "other",
    "per_diem": "other",
}

SENIORITY_LEVELS = {
    "internship": "internship",
    "intern": "internship",
    "entry": "entry",
    "entry_level": "entry",
    "entry level": "entry",
    "junior": "entry",
    "associate": "associate",
    "mid_senior": "mid_senior",
    "mid-senior level": "mid_senior",
    "mid_senior_level": "mid_senior",
    "mid-senior": "mid_senior",
    "senior": "mid_senior",
    "director": "director",
    "executive": "executive",
    "not_applicable": "not_applicable",
    "not applicable": "not_applicable",
}


def _snake(value: str) -> str:
    return re.sub(r"[^a-z0-9]+", "_", value.strip().lower()).strip("_")


def canonical_employment_type(value: Any) -> str | None:
    if not value:
        return None
    text = str(value).strip()
    key = text.lower()
    if key in EMPLOYMENT_TYPES:
        return EMPLOYMENT_TYPES[key]
    key = _snake(text)
    return EMPLOYMENT_TYPES.get(key, "other")


def canonical_seniority(value: Any) -> str | None:
    if not value:
        return None
    text = str(value).strip()
    key = text.lower()
    if key in SENIORITY_LEVELS:
        return SENIORITY_LEVELS[key]
    return SENIORITY_LEVELS.get(_snake(text))


def _parse_list(value: Any) -> list[str]:
    if value is None:
        return []
    if isinstance(value, (list, tuple)):
        return [str(v) for v in value if v is not None]
    if isinstance(value, str):
        text = value.strip()
        if not text:
            return []
        try:
            parsed = json.loads(text)
            if isinstance(parsed, list):
                return [str(v) for v in parsed if v is not None]
            if parsed is None:
                return []
            return [str(parsed)]
        except (ValueError, TypeError):
            return [text]
    return [str(value)]


def _int_or_none(value: Any) -> int | None:
    if value is None or value == "":
        return None
    try:
        return int(float(value))
    except (ValueError, TypeError):
        return None


def _float_or_none(value: Any) -> float | None:
    if value is None or value == "":
        return None
    try:
        return float(value)
    except (ValueError, TypeError):
        return None


def _bool_or_false(value: Any) -> bool:
    if value is None:
        return False
    if isinstance(value, str):
        return value.strip().lower() in {"1", "true", "yes"}
    return bool(value)


TITLE_SUFFIX_RE = re.compile(
    r"\b(?:i{1,3}|iv|v|1|2|3|4|5|junior|senior|sr|jr|lead|principal|staff|associate)\b",
    re.I,
)


def normalized_title_key(title: str | None) -> str:
    text = re.sub(r"[^a-z0-9+#]+", " ", (title or "").lower())
    words: list[str] = []
    for word in text.split():
        if word in {"junior", "senior", "sr", "jr", "lead", "principal", "staff", "i", "ii", "iii", "iv", "v", "1", "2", "3", "4", "5"}:
            continue
        words.append(word)
    return " ".join(words) or " ".join(text.split())


def title_id_for(title: str | None) -> int | None:
    if not title or not title.strip():
        return None
    digest = hashlib.sha1(normalized_title_key(title).encode("utf-8")).digest()
    return int.from_bytes(digest[:4], "big") % 1_900_000_000 + 1


def posted_precision(row: dict[str, Any]) -> str | None:
    precision = row.get("posted_at_precision")
    if precision in {"exact", "day", "month"}:
        return precision
    exact = row.get("posted_at_exact")
    if isinstance(exact, str) and "T" in exact:
        return "exact"
    posted = row.get("posted_at") or row.get("posted_at_exact")
    if isinstance(posted, str):
        if re.match(r"^\d{4}-\d{2}-\d{2}$", posted):
            return "day"
        if re.match(r"^\d{4}-\d{2}$", posted):
            return "month"
    return None


def canonical_posted_at(row: dict[str, Any], precision: str | None) -> str | None:
    posted = row.get("posted_at")
    exact = row.get("posted_at_exact")
    if precision == "exact":
        return exact or posted
    return posted or (exact[:10] if isinstance(exact, str) else exact)


def canonical_job(row: dict[str, Any]) -> dict[str, Any]:
    precision = posted_precision(row)
    industries = _parse_list(row.get("industries"))
    job_functions = _parse_list(row.get("job_functions"))
    industry_ids = [_int_or_none(v) for v in _parse_list(row.get("industry_ids"))]
    source = (row.get("source") or "search").strip().lower()
    if source in {"id", "by_id", "recovered", "detail"}:
        source = "id"
    else:
        source = "search"
    title = row.get("title")
    return {
        "job_id": _int_or_none(row.get("job_id")),
        "title": title,
        "title_id": _int_or_none(row.get("title_id")) or title_id_for(title),
        "description_html": row.get("description_html"),
        "source": source,
        "company_name": row.get("company_name"),
        "company_id": _int_or_none(row.get("company_id")),
        "company_slug": row.get("company_slug"),
        "location": row.get("location"),
        "country_code": row.get("country_code"),
        "geo_id": _int_or_none(row.get("geo_id")),
        "employment_type": canonical_employment_type(row.get("employment_type")),
        "industries": industries,
        "industry_ids": [v for v in industry_ids if v is not None],
        "seniority": canonical_seniority(row.get("seniority")),
        "job_functions": job_functions,
        "salary_raw": row.get("salary_raw"),
        "salary_min": _float_or_none(row.get("salary_min")),
        "salary_max": _float_or_none(row.get("salary_max")),
        "salary_currency": row.get("salary_currency"),
        "salary_period": row.get("salary_period"),
        "applicant_count": _int_or_none(row.get("applicant_count")),
        "applicant_count_capped": _bool_or_false(row.get("applicant_count_capped")),
        "applicant_count_early": _bool_or_false(row.get("applicant_count_early")),
        "posted_at": canonical_posted_at(row, precision),
        "posted_at_precision": precision,
        "first_seen_at": row.get("first_seen_at"),
        "last_seen_at": row.get("last_seen_at"),
        "fetched_at": row.get("fetched_at") or row.get("detail_fetched_at"),
        "closed_at": row.get("closed_at"),
    }


def csv_value(value: Any) -> Any:
    if value is None:
        return ""
    if isinstance(value, bool):
        return "true" if value else "false"
    if isinstance(value, (list, dict)):
        return json.dumps(value, ensure_ascii=False)
    return value
