import json
from typing import Any

from app.db import db, now_iso
from app.service.errors import NotFoundError, ServiceError

LEAD_TYPES = {"job", "company", "person", "post"}

LEAD_SELECT = (
    "SELECT l.id, COALESCE(l.lead_type, 'job') AS lead_type, COALESCE(l.lead_type, 'job') AS type, "
    "l.job_id, COALESCE(l.target_id, CAST(l.job_id AS TEXT)) AS target_id, l.list_id, l.note, l.created_at, "
    "ll.name AS list_name, COALESCE(l.title, j.title) AS title, "
    "COALESCE(l.subtitle, j.company_name) AS subtitle, j.company_name, j.location, j.country_code, "
    "j.posted_at, j.closed_at, l.url, l.data_json "
    "FROM leads l LEFT JOIN lead_lists ll ON ll.id = l.list_id "
    "LEFT JOIN jobs j ON j.job_id = l.job_id"
)


def _normalize_type(value: str | None) -> str:
    raw = (value or "job").strip().lower().replace("-", "_")
    aliases = {
        "jobs": "job", "companies": "company", "people": "person", "persons": "person",
        "profile": "person", "profiles": "person", "posts": "post",
    }
    raw = aliases.get(raw, raw)
    if raw not in LEAD_TYPES:
        raise ServiceError("validation_error", f"unsupported lead type: {value}", 422)
    return raw


def _format_lead(row: Any) -> dict[str, Any]:
    item = dict(row)
    raw = item.pop("data_json", None)
    if raw:
        try:
            item["data"] = json.loads(raw)
        except (TypeError, ValueError):
            item["data"] = None
    else:
        item["data"] = None
    return item


def list_lead_lists() -> list[dict[str, Any]]:
    with db() as conn:
        rows = conn.execute(
            "SELECT ll.id, ll.name, ll.created_at, "
            "(SELECT COUNT(*) FROM leads x WHERE x.list_id = ll.id) AS lead_count "
            "FROM lead_lists ll ORDER BY ll.id"
        ).fetchall()
    return [dict(row) for row in rows]


def create_lead_list(name: str) -> dict[str, Any]:
    clean = (name or "").strip()
    if not clean:
        raise ServiceError("validation_error", "name is required", 422)
    with db() as conn:
        conn.execute("INSERT OR IGNORE INTO lead_lists (name, created_at) VALUES (?, ?)", (clean, now_iso()))
        row = conn.execute(
            "SELECT ll.id, ll.name, ll.created_at, 0 AS lead_count FROM lead_lists ll WHERE ll.name = ?", (clean,)
        ).fetchone()
    return dict(row)


def list_leads(
    list_id: int | None = None,
    list_name: str | None = None,
    limit: int = 50,
    offset: int = 0,
    lead_type: str | None = None,
) -> dict[str, Any]:
    limit = max(1, min(int(limit or 50), 200))
    offset = max(0, int(offset or 0))
    where: list[str] = []
    params: list[Any] = []
    if list_id is not None:
        where.append("l.list_id = ?")
        params.append(int(list_id))
    elif list_name:
        where.append("ll.name = ?")
        params.append(list_name.strip())
    if lead_type:
        where.append("COALESCE(l.lead_type, 'job') = ?")
        params.append(_normalize_type(lead_type))
    where_sql = (" WHERE " + " AND ".join(where)) if where else ""
    with db() as conn:
        total = conn.execute(
            f"SELECT COUNT(*) FROM leads l LEFT JOIN lead_lists ll ON ll.id = l.list_id{where_sql}", params
        ).fetchone()[0]
        rows = conn.execute(
            f"{LEAD_SELECT}{where_sql} ORDER BY l.created_at DESC, l.id DESC LIMIT ? OFFSET ?",
            (*params, limit, offset),
        ).fetchall()
    return {
        "total": total,
        "page": offset // limit + 1,
        "limit": limit,
        "data": [_format_lead(row) for row in rows],
    }


def _resolve_target(
    conn: Any, lead_type: str, target_id: Any,
    title: str | None, subtitle: str | None, url: str | None,
) -> tuple[str, dict[str, Any] | None]:
    if lead_type == "job":
        try:
            job_int = int(target_id)
        except (TypeError, ValueError):
            raise ServiceError("validation_error", "job_id must be an integer", 422)
        job = conn.execute("SELECT * FROM jobs WHERE job_id = ?", (job_int,)).fetchone()
        if job is None:
            raise NotFoundError("job_not_found", f"job {job_int} not found")
        url_value = url or f"https://www.linkedin.com/jobs/view/{job_int}"
        return str(job_int), {"title": job["title"], "subtitle": job["company_name"], "url": url_value}

    target = str(target_id or "").strip()
    if not target:
        raise ServiceError("validation_error", f"id is required for lead type {lead_type}", 422)

    if lead_type == "company":
        row = None
        if target.isdigit():
            row = conn.execute("SELECT * FROM companies WHERE company_id = ?", (int(target),)).fetchone()
        if row is None:
            row = conn.execute(
                "SELECT * FROM companies WHERE slug = ? OR lower(name) = lower(?)", (target, target)
            ).fetchone()
        if row is None and target.isdigit():
            row = conn.execute("SELECT * FROM linkedin_companies WHERE company_id = ?", (int(target),)).fetchone()
        if row is not None:
            name = row["name"] if "name" in row.keys() else title
            if "company_name" in row.keys():
                name = name or row["company_name"]
            slug = row["slug"] if "slug" in row.keys() else None
            title = title or name
            subtitle = subtitle or "company"
            url = url or (f"https://www.linkedin.com/company/{slug}" if slug else None)
            return target, {"title": title, "subtitle": subtitle, "url": url}
        if title is None and subtitle is None:
            raise NotFoundError("company_not_found", f"company {target} not found")
        return target, {"title": title, "subtitle": subtitle or "company", "url": url}

    if lead_type == "person":
        row = conn.execute("SELECT * FROM linkedin_people WHERE person_id = ?", (target,)).fetchone()
        if row is not None:
            title = title or row["name"]
            subtitle = subtitle or row["headline"]
            url = url or row["profile_url"]
        return target, {"title": title, "subtitle": subtitle, "url": url}

    if lead_type == "post":
        row = conn.execute("SELECT * FROM linkedin_posts WHERE post_id = ?", (target,)).fetchone()
        if row is not None:
            title = title or (row["text"] or "")[:120]
            subtitle = subtitle or row["author_name"]
            url = url or row["url"]
        return target, {"title": title, "subtitle": subtitle, "url": url}

    raise ServiceError("validation_error", f"unsupported lead type: {lead_type}", 422)


def save_lead(
    job_id: int | None = None,
    list_id: int | None = None,
    list_name: str | None = None,
    note: str | None = None,
    lead_type: str | None = None,
    target_id: Any = None,
    title: str | None = None,
    subtitle: str | None = None,
    url: str | None = None,
    data: dict[str, Any] | None = None,
) -> dict[str, Any]:
    kind = _normalize_type(lead_type if lead_type else ("job" if (job_id is not None or target_id is None) else "job"))
    if job_id is not None and target_id is None:
        target_id = job_id
    with db() as conn:
        target, resolved = _resolve_target(conn, kind, target_id, title, subtitle, url)
        if resolved:
            title = title or resolved.get("title")
            subtitle = subtitle or resolved.get("subtitle")
            url = url or resolved.get("url")
        stored_job_id = int(target) if kind == "job" else (int(job_id) if job_id is not None else None)
        if list_id is None:
            target_name = (list_name or "default").strip() or "default"
            conn.execute(
                "INSERT OR IGNORE INTO lead_lists (name, created_at) VALUES (?, ?)", (target_name, now_iso())
            )
            list_id = conn.execute("SELECT id FROM lead_lists WHERE name = ?", (target_name,)).fetchone()["id"]
        else:
            row = conn.execute("SELECT id FROM lead_lists WHERE id = ?", (int(list_id),)).fetchone()
            if row is None:
                raise NotFoundError("list_not_found", f"lead list {list_id} not found")
            list_id = row["id"]
        existing = conn.execute(
            "SELECT id FROM leads WHERE list_id = ? AND COALESCE(lead_type, 'job') = ? "
            "AND COALESCE(target_id, CAST(job_id AS TEXT)) = ?",
            (list_id, kind, target),
        ).fetchone()
        data_json = json.dumps(data, ensure_ascii=False) if data else None
        if existing:
            lead_id = existing["id"]
            if note is not None:
                conn.execute("UPDATE leads SET note = ? WHERE id = ?", (note, lead_id))
            if title or subtitle or url or data_json:
                conn.execute(
                    "UPDATE leads SET title = COALESCE(?, title), subtitle = COALESCE(?, subtitle), "
                    "url = COALESCE(?, url), data_json = COALESCE(?, data_json) WHERE id = ?",
                    (title, subtitle, url, data_json, lead_id),
                )
        else:
            cur = conn.execute(
                "INSERT INTO leads (lead_type, job_id, target_id, list_id, note, title, subtitle, url, data_json, created_at) "
                "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
                (kind, stored_job_id, target, list_id, note, title, subtitle, url, data_json, now_iso()),
            )
            lead_id = cur.lastrowid
        row = conn.execute(f"{LEAD_SELECT} WHERE l.id = ?", (lead_id,)).fetchone()
    return _format_lead(row)
