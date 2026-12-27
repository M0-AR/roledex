import json
from typing import Any

from app.config import settings
from app.db import db, now_iso
from app.service import webhooks
from app.service.errors import ServiceError

EVENT_CATEGORIES = {
    "job": None,
    "lifecycle": {"job.created", "job.closed", "job.reopened", "job.recovered"},
    "update": {"job.updated"},
    "updates": {"job.updated"},
    "created": {"job.created"},
    "updated": {"job.updated"},
    "closed": {"job.closed"},
    "reopened": {"job.reopened"},
    "recovered": {"job.recovered"},
    "all": None,
}

TRACKED_FIELDS = (
    "title",
    "company_id",
    "company_name",
    "company_slug",
    "location",
    "city",
    "region",
    "country_code",
    "workplace_type",
    "seniority",
    "employment_type",
    "job_functions",
    "industries",
    "posted_at",
    "posted_at_exact",
    "salary_raw",
    "salary_min",
    "salary_max",
    "salary_currency",
    "salary_period",
    "salary_annual_usd_min",
    "salary_annual_usd_max",
    "applicant_count",
    "easy_apply",
    "closed_at",
    "detail_status",
    "skills",
    "quality_score",
    "repost_of",
    "source",
)


def _decode(value: Any) -> Any:
    if isinstance(value, str) and value[:1] in ("[", "{"):
        try:
            return json.loads(value)
        except (TypeError, ValueError):
            return value
    return value


def diff_rows(before: Any, after: Any) -> dict[str, dict[str, Any]]:
    before = dict(before or {})
    after = dict(after or {})
    changed: dict[str, dict[str, Any]] = {}
    for field in TRACKED_FIELDS:
        old = _decode(before.get(field))
        new = _decode(after.get(field))
        if old != new:
            changed[field] = {"from": old, "to": new}
    return changed


def record(
    conn: Any,
    job_id: int,
    event: str,
    changed: dict[str, Any] | None = None,
    observed_at: str | None = None,
) -> int:
    stamp = observed_at or now_iso()
    cur = conn.execute(
        "INSERT INTO job_events (job_id, event, changed_json, observed_at) VALUES (?, ?, ?, ?)",
        (
            int(job_id),
            event,
            json.dumps(changed, ensure_ascii=False) if changed else None,
            stamp,
        ),
    )
    event_id = int(cur.lastrowid)
    job_row = conn.execute(
        "SELECT title, company_name FROM jobs WHERE job_id = ?", (int(job_id),)
    ).fetchone()
    webhooks.enqueue_in_conn(
        conn,
        event,
        {
            "event_id": event_id,
            "job_id": int(job_id),
            "observed_at": stamp,
            "changed": changed,
            "title": job_row["title"] if job_row else None,
            "company_name": job_row["company_name"] if job_row else None,
        },
        key=f"job_event:{event_id}",
    )
    return event_id


def record_diff(conn: Any, before: Any, after: Any, event: str) -> dict[str, Any]:
    changed = diff_rows(before, after)
    if changed:
        record(conn, int(dict(after)["job_id"]), event, changed)
    return changed


def _event_from_row(row: Any) -> dict[str, Any]:
    item = dict(row)
    raw = item.pop("changed_json", None)
    if raw:
        try:
            item["changed"] = json.loads(raw)
        except (TypeError, ValueError):
            item["changed"] = None
    else:
        item["changed"] = None
    return item


def list_job_events(job_id: int, limit: int = 50, offset: int = 0) -> dict[str, Any]:
    limit = max(1, min(int(limit or 50), 200))
    offset = max(0, int(offset or 0))
    with db() as conn:
        total = conn.execute(
            "SELECT COUNT(*) FROM job_events WHERE job_id = ?", (int(job_id),)
        ).fetchone()[0]
        rows = conn.execute(
            "SELECT e.*, j.title, j.company_name FROM job_events e "
            "LEFT JOIN jobs j ON j.job_id = e.job_id "
            "WHERE e.job_id = ? ORDER BY e.id DESC LIMIT ? OFFSET ?",
            (int(job_id), limit, offset),
        ).fetchall()
    return {
        "job_id": int(job_id),
        "total": total,
        "page": offset // limit + 1,
        "limit": limit,
        "data": [_event_from_row(row) for row in rows],
    }


def events_after(event_id: int, limit: int = 200) -> list[dict[str, Any]]:
    with db() as conn:
        rows = conn.execute(
            "SELECT e.*, j.title, j.company_name FROM job_events e "
            "LEFT JOIN jobs j ON j.job_id = e.job_id "
            "WHERE e.id > ? ORDER BY e.id LIMIT ?",
            (int(event_id), max(1, min(int(limit), 500))),
        ).fetchall()
    events = []
    for row in rows:
        item = dict(row)
        raw = item.pop("changed_json", None)
        if raw:
            try:
                item["changed"] = json.loads(raw)
            except (TypeError, ValueError):
                item["changed"] = None
        else:
            item["changed"] = None
        events.append(item)
    return events


def _category_filter(category: str | None) -> tuple[list[str], list[Any]]:
    if not category:
        return [], []
    key = str(category).strip().lower()
    if key in {"", "all"}:
        return [], []
    if key in {"job", "jobs"}:
        return ["e.event LIKE 'job.%'"], []
    if key in {"lifecycle", "update", "updates"}:
        values = sorted(EVENT_CATEGORIES[key])
        marks = ", ".join("?" for _ in values)
        return [f"e.event IN ({marks})"], values
    if key in {"created", "updated", "closed", "reopened", "recovered"}:
        return ["e.event = ?"], [f"job.{key}"]
    if key.startswith("job.") and key in webhooks.ALLOWED_EVENTS:
        return ["e.event = ?"], [key]
    allowed = "job, lifecycle, update, created, updated, closed, reopened, recovered, all"
    raise ServiceError(
        "validation_error",
        f"unsupported event category: {category}; allowed: {allowed}",
        422,
    )


def _retention_metadata(conn: Any, cursor: int | None) -> dict[str, Any]:
    bounds = conn.execute(
        "SELECT MIN(id) AS oldest_id, MAX(id) AS newest_id FROM job_events"
    ).fetchone()
    oldest_id = bounds["oldest_id"] if bounds else None
    newest_id = bounds["newest_id"] if bounds else None
    oldest = (
        conn.execute("SELECT id, observed_at FROM job_events WHERE id = ?", (oldest_id,)).fetchone()
        if oldest_id is not None
        else None
    )
    newest = (
        conn.execute("SELECT id, observed_at FROM job_events WHERE id = ?", (newest_id,)).fetchone()
        if newest_id is not None
        else None
    )
    days = max(0, int(settings.job_event_retention_days or 0))
    oldest_observed = oldest["observed_at"] if oldest else None
    newest_observed = newest["observed_at"] if newest else None
    cursor_before_retention = bool(
        cursor is not None
        and oldest_id is not None
        and int(cursor) < int(oldest_id) - 1
    )
    return {
        "policy": "days" if days else "indefinite",
        "days": days if days else None,
        "oldest_event_id": oldest_id,
        "newest_event_id": newest_id,
        "oldest_cursor": oldest_id,
        "newest_cursor": newest_id,
        "oldest_observed_at": oldest_observed,
        "newest_observed_at": newest_observed,
        "cursor_before_retention": cursor_before_retention,
        "cursor_expired": cursor_before_retention,
    }


def list_changes(
    since: str | None = None,
    event: str | None = None,
    limit: int = 50,
    offset: int = 0,
    cursor: int | None = None,
    job_id: int | None = None,
    category: str | None = None,
    company: str | None = None,
) -> dict[str, Any]:
    limit = max(1, min(int(limit or 50), 200))
    offset = max(0, int(offset or 0))
    where: list[str] = []
    params: list[Any] = []
    if since:
        where.append("e.observed_at >= ?")
        params.append(since)
    if event:
        where.append("e.event = ?")
        params.append(event)
    if job_id is not None:
        where.append("e.job_id = ?")
        params.append(int(job_id))
    if company and str(company).strip():
        clean_company = str(company).strip()
        if clean_company.isdigit():
            where.append("j.company_id = ?")
            params.append(int(clean_company))
        else:
            where.append(
                "(lower(COALESCE(j.company_slug, '')) = lower(?) "
                "OR lower(COALESCE(j.company_name, '')) LIKE '%' || lower(?) || '%')"
            )
            params.extend([clean_company, clean_company])
    if category:
        cat_sql, cat_params = _category_filter(category)
        where.extend(cat_sql)
        params.extend(cat_params)
    base_where_sql = (" WHERE " + " AND ".join(where)) if where else ""
    page_where = list(where)
    page_params_base = list(params)
    if cursor is not None:
        page_where.append("e.id > ?")
        page_params_base.append(int(cursor))
    page_where_sql = (" WHERE " + " AND ".join(page_where)) if page_where else ""
    if cursor is not None:
        order_sql = "ORDER BY e.id ASC LIMIT ?"
        page_params: list[Any] = [*page_params_base, limit + 1]
    else:
        order_sql = "ORDER BY e.id DESC LIMIT ? OFFSET ?"
        page_params = [*page_params_base, limit, offset]
    with db() as conn:
        total = conn.execute(
            "SELECT COUNT(*) FROM job_events e LEFT JOIN jobs j ON j.job_id = e.job_id"
            f"{base_where_sql}",
            params,
        ).fetchone()[0]
        rows = conn.execute(
            "SELECT e.*, j.title, j.company_name FROM job_events e "
            "LEFT JOIN jobs j ON j.job_id = e.job_id"
            f"{page_where_sql} {order_sql}",
            page_params,
        ).fetchall()
        retention = _retention_metadata(conn, cursor)
    if cursor is not None:
        has_more = len(rows) > limit
        rows = rows[:limit]
        data = [_event_from_row(row) for row in rows]
        next_cursor = int(data[-1]["id"]) if data else int(cursor)
        page = 1
    else:
        data = [_event_from_row(row) for row in rows]
        has_more = offset + len(data) < total
        next_cursor = int(data[0]["id"]) if data else None
        page = offset // limit + 1
    return {
        "total": total,
        "page": page,
        "limit": limit,
        "data": data,
        "next_cursor": next_cursor,
        "has_more": has_more,
        "cursor": int(cursor) if cursor is not None else None,
        "retention": retention,
    }
