import json
import re
from typing import Any
from urllib.parse import unquote

from selectolax.lexbor import LexborHTMLParser

from app.collector.http import CollectorError, GuestClient

DETAIL_URL = "https://www.linkedin.com/jobs-guest/jobs/api/jobPosting/{job_id}"
VIEW_URL = "https://www.linkedin.com/jobs/view/{job_id}"

COMPANY_URN_RE = re.compile(r"urn:li:company:(\d+)")
COMPANY_SLUG_RE = re.compile(r"/company/([^/?#]+)")
APPLICANT_COUNT_RE = re.compile(r"(\d[\d,]*)\s+applicants?", re.I)
APPLICANTS_OVER_RE = re.compile(r"over\s+([\d,]+)\s+applicants?", re.I)

EMPLOYMENT_MAP_JSONLD = {
    "FULL_TIME": "Full-time",
    "PART_TIME": "Part-time",
    "CONTRACTOR": "Contract",
    "TEMPORARY": "Temporary",
    "INTERN": "Internship",
    "VOLUNTEER": "Volunteer",
    "PER_DIEM": "Per Diem",
    "OTHER": "Other",
}
SALARY_UNIT_MAP = {"YEAR": "year", "MONTH": "month", "WEEK": "week", "DAY": "day", "HOUR": "hour"}


def _clean(text: str | None) -> str | None:
    if not text:
        return None
    cleaned = re.sub(r"\s+", " ", text).strip()
    return cleaned or None


def _first_text(node: Any, selector: str) -> str | None:
    el = node.css_first(selector)
    return _clean(el.text(separator=" ")) if el else None


def _html_to_text(html: str | None) -> str:
    if not html:
        return ""
    tree = LexborHTMLParser(html)
    if tree.root is None:
        return ""
    text = tree.root.text(separator="\n", strip=True)
    text = re.sub(r"[ \t]+", " ", text)
    text = re.sub(r"\n{3,}", "\n\n", text)
    return text.strip()


def _float_or_none(value: Any) -> float | None:
    if value is None or isinstance(value, bool):
        return None
    try:
        return float(value)
    except (TypeError, ValueError):
        return None


def _iter_jsonld(tree: LexborHTMLParser):
    for script in tree.css('script[type="application/ld+json"]'):
        raw = (script.text() or "").strip()
        if not raw:
            continue
        try:
            data = json.loads(raw)
        except ValueError:
            continue
        stack = data if isinstance(data, list) else [data]
        while stack:
            item = stack.pop()
            if not isinstance(item, dict):
                continue
            graph = item.get("@graph")
            if isinstance(graph, list):
                stack.extend(graph)
            yield item


def _find_job_posting(tree: LexborHTMLParser) -> dict[str, Any] | None:
    for item in _iter_jsonld(tree):
        kind = item.get("@type")
        if kind == "JobPosting" or (isinstance(kind, list) and "JobPosting" in kind):
            return item
    return None


def _jsonld_location(job_posting: dict[str, Any]) -> str | None:
    loc = job_posting.get("jobLocation")
    if isinstance(loc, list):
        loc = loc[0] if loc else None
    parts: list[str] = []
    if isinstance(loc, dict):
        addr = loc.get("address")
        if isinstance(addr, dict):
            for key in ("addressLocality", "addressRegion", "addressCountry"):
                value = addr.get(key)
                if isinstance(value, dict):
                    value = value.get("name")
                if value:
                    parts.append(str(value))
        if not parts and loc.get("name"):
            parts.append(str(loc["name"]))
    text = ", ".join(parts).strip()
    if not text and str(job_posting.get("jobLocationType") or "").upper() == "TELECOMMUTE":
        return "Remote"
    return text or None


def _jsonld_salary(job_posting: dict[str, Any]) -> dict[str, Any]:
    base = job_posting.get("baseSalary")
    if not isinstance(base, dict):
        return {}
    out: dict[str, Any] = {}
    value = base.get("value")
    if isinstance(value, dict):
        out["salary_min"] = _float_or_none(value.get("minValue"))
        out["salary_max"] = _float_or_none(value.get("maxValue"))
        if out["salary_min"] is None and out["salary_max"] is None:
            single = _float_or_none(value.get("value"))
            if single is not None:
                out["salary_min"] = single
                out["salary_max"] = single
        unit = str(value.get("unitText") or "").upper()
        if unit in SALARY_UNIT_MAP:
            out["salary_period"] = SALARY_UNIT_MAP[unit]
    elif isinstance(value, (int, float)) and not isinstance(value, bool):
        out["salary_min"] = float(value)
        out["salary_max"] = float(value)
    currency = base.get("currency")
    if currency:
        out["salary_currency"] = str(currency).upper()
    if out.get("salary_min") is None and out.get("salary_max") is None:
        out.pop("salary_period", None)
    return out


def parse_detail_html(html: str, job_id: int | str | None = None) -> dict[str, Any]:
    out: dict[str, Any] = {}
    if not html:
        return out
    tree = LexborHTMLParser(html)

    job_posting = _find_job_posting(tree)
    if job_posting:
        title = _clean(job_posting.get("title"))
        if title:
            out["title"] = title
        desc_html = job_posting.get("description")
        if isinstance(desc_html, str) and desc_html.strip():
            out["description_html"] = desc_html
            out["description_text"] = _html_to_text(desc_html)
        date_posted = job_posting.get("datePosted")
        if date_posted:
            out["posted_at_exact"] = str(date_posted)
        emp = job_posting.get("employmentType")
        if isinstance(emp, list):
            emp = emp[0] if emp else None
        if emp:
            key = str(emp).upper()
            out["employment_type"] = EMPLOYMENT_MAP_JSONLD.get(key, str(emp).replace("_", " ").title())
        org = job_posting.get("hiringOrganization")
        if isinstance(org, dict):
            if org.get("name"):
                out["company_name"] = _clean(str(org["name"]))
            same_as = org.get("sameAs")
            if isinstance(same_as, str):
                match = COMPANY_SLUG_RE.search(same_as)
                if match:
                    out["company_slug"] = unquote(match.group(1)).strip() or None
            logo = org.get("logo")
            if isinstance(logo, str) and logo:
                out["company_logo_url"] = logo
            elif isinstance(logo, dict) and logo.get("url"):
                out["company_logo_url"] = str(logo["url"])
        location = _jsonld_location(job_posting)
        if location:
            out["location"] = location
        if str(job_posting.get("jobLocationType") or "").upper() == "TELECOMMUTE":
            out["workplace_type"] = "remote"
        out.update(_jsonld_salary(job_posting))
        identifier = job_posting.get("identifier")
        if isinstance(identifier, dict) and identifier.get("value") and job_id is None:
            job_id = identifier.get("value")

    if not out.get("title"):
        el = (
            tree.css_first(".top-card-layout__title")
            or tree.css_first(".topcard__title")
            or tree.css_first("h1")
        )
        if el:
            out["title"] = _clean(el.text(separator=" "))

    if not out.get("company_name"):
        el = (
            tree.css_first("a.topcard__org-name-link")
            or tree.css_first(".top-card-layout__second-subline a")
            or tree.css_first(".topcard__flavor")
        )
        if el:
            out["company_name"] = _clean(el.text(separator=" "))

    if not out.get("company_slug"):
        el = tree.css_first("a.topcard__org-name-link") or tree.css_first(".top-card-layout__second-subline a")
        if el:
            match = COMPANY_SLUG_RE.search(el.attrs.get("href") or "")
            if match:
                out["company_slug"] = unquote(match.group(1)).strip() or None

    if not out.get("location"):
        el = tree.css_first(".topcard__flavor--bullet") or tree.css_first(".job-search-card__location")
        if el:
            out["location"] = _clean(el.text(separator=" "))

    if not out.get("description_html"):
        desc_el = tree.css_first(".show-more-less-html__markup")
        if desc_el is not None:
            inner = (desc_el.inner_html or "").strip()
            if inner:
                out["description_html"] = inner
                out["description_text"] = _html_to_text(inner)

    posted_time_text = _first_text(tree, ".posted-time-ago__text")
    if posted_time_text:
        out["posted_time_text"] = posted_time_text

    if out.get("salary_min") is None and not out.get("salary_raw"):
        sal_el = tree.css_first(".salary.compensation__salary") or tree.css_first(".compensation__salary")
        if sal_el is not None:
            raw = _clean(sal_el.text(separator=" "))
            if raw:
                out["salary_raw"] = raw

    criteria: dict[str, str] = {}
    for item in tree.css(".description__job-criteria-item"):
        label = _first_text(item, ".description__job-criteria-subheader")
        value = _first_text(item, ".description__job-criteria-text")
        if label and value:
            criteria[label.lower()] = value
    if criteria.get("seniority level"):
        out["seniority"] = criteria["seniority level"]
    if criteria.get("employment type") and not out.get("employment_type"):
        out["employment_type"] = criteria["employment type"]
    if criteria.get("job function"):
        out["job_functions"] = [s.strip() for s in criteria["job function"].split(",") if s.strip()]
    if criteria.get("industries"):
        out["industries"] = [s.strip() for s in criteria["industries"].split(",") if s.strip()]

    applicants_txt = _first_text(tree, ".num-applicants__caption")
    if applicants_txt:
        low = applicants_txt.lower()
        if "early applicant" in low:
            out["applicant_count_early"] = 1
        else:
            over = APPLICANTS_OVER_RE.search(applicants_txt)
            if over:
                out["applicant_count"] = int(over.group(1).replace(",", ""))
                out["applicant_count_capped"] = 1
            else:
                match = APPLICANT_COUNT_RE.search(applicants_txt)
                if match:
                    out["applicant_count"] = int(match.group(1).replace(",", ""))
                    out["applicant_count_capped"] = 0

    body_text = ""
    if tree.body is not None:
        body_text = (tree.body.text(separator=" ", strip=True) or "").lower()
    if "easy apply" in body_text:
        out["easy_apply"] = 1
    if "company site" in body_text or "company website" in body_text:
        out["offsite_apply"] = 1

    match = COMPANY_URN_RE.search(html)
    if match:
        out["company_id"] = int(match.group(1))

    if job_id is not None:
        try:
            out["job_id"] = int(job_id)
        except (TypeError, ValueError):
            pass

    if out.get("description_text"):
        out["detail_status"] = "full"
    elif out.get("title"):
        out["detail_status"] = "partial"
    else:
        out["detail_status"] = "minimal"
    method = "jsonld" if job_posting else "html"
    meta: dict[str, Any] = {
        "detail_source": "detail",
        "detail_extraction_method": method,
        "extraction_method": method,
    }
    if job_id is not None:
        try:
            meta["detail_endpoint"] = DETAIL_URL.format(job_id=int(job_id))
        except (TypeError, ValueError):
            pass
    out["_provenance"] = meta
    return out


def _is_empty(value: Any) -> bool:
    return value is None or value == "" or value == [] or value == {}


def fetch_detail(client: GuestClient, job_id: int) -> dict[str, Any]:
    job_id = int(job_id)
    detail_url = DETAIL_URL.format(job_id=job_id)
    resp = client.get(detail_url)
    if resp.status_code in (404, 410):
        return {"closed": True, "job_id": job_id}
    parsed = parse_detail_html(resp.text, job_id)
    if not parsed.get("title") and not parsed.get("description_html"):
        return {"closed": True, "job_id": job_id}
    primary_meta = parsed.get("_provenance") if isinstance(parsed.get("_provenance"), dict) else {}
    parsed["_provenance"] = {
        "detail_source": "detail",
        "detail_endpoint": detail_url,
        "detail_extraction_method": primary_meta.get("detail_extraction_method") or "html",
    }
    needs_fallback = not parsed.get("title") or not parsed.get("description_html")
    if needs_fallback:
        view_url = VIEW_URL.format(job_id=job_id)
        view_resp = None
        try:
            view_resp = client.get(view_url)
        except CollectorError:
            view_resp = None
        if view_resp is not None and view_resp.status_code == 200:
            view_parsed = parse_detail_html(view_resp.text, job_id)
            view_meta = (
                view_parsed.get("_provenance")
                if isinstance(view_parsed.get("_provenance"), dict)
                else {}
            )
            used_view = False
            for key, value in view_parsed.items():
                if key == "_provenance":
                    continue
                if _is_empty(parsed.get(key)) and not _is_empty(value):
                    parsed[key] = value
                    used_view = True
            if used_view:
                parsed["_provenance"] = {
                    "detail_source": "view_fallback",
                    "detail_endpoint": view_url,
                    "detail_extraction_method": view_meta.get("detail_extraction_method") or "html",
                }
    if not parsed.get("title") and not parsed.get("description_html"):
        return {"closed": True, "job_id": job_id}
    parsed["closed"] = False
    return parsed
