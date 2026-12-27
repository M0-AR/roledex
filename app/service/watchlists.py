import json
from typing import Any

from app.collector.runner import run_watchlist
from app.db import db, now_iso
from app.service.errors import NotFoundError, ServiceError

ALLOWED_POSTED = {"24h", "3d", "7d", "30d"}
ALLOWED_EMPLOYMENT = {"full-time", "part-time", "contract", "temporary", "internship", "volunteer"}
ALLOWED_WORKPLACE = {"on-site", "remote", "hybrid"}


def watchlist_from_row(row: Any) -> dict[str, Any]:
    d = dict(row)
    try:
        filters = json.loads(d.get("filters_json") or "{}")
    except (ValueError, TypeError):
        filters = {}
    if not isinstance(filters, dict):
        filters = {}
    return {
        "id": d["id"],
        "name": d["name"],
        "keywords": d["keywords"],
        "location": d.get("location"),
        "geo_id": d.get("geo_id"),
        "filters": filters,
        "active": bool(d["active"]),
        "created_at": d.get("created_at"),
        "last_run_at": d.get("last_run_at"),
    }


def _normalize_filters(filters: dict[str, Any] | None) -> dict[str, Any]:
    if filters is None:
        return {}
    if not isinstance(filters, dict):
        raise ServiceError("validation_error", "filters must be an object", 422)
    clean: dict[str, Any] = {}
    if filters.get("posted") not in (None, ""):
        posted = str(filters["posted"]).lower()
        if posted not in ALLOWED_POSTED:
            raise ServiceError("validation_error", f"filters.posted must be one of {sorted(ALLOWED_POSTED)}", 422)
        clean["posted"] = posted
    if filters.get("employment") not in (None, ""):
        employment = str(filters["employment"]).lower()
        if employment not in ALLOWED_EMPLOYMENT:
            raise ServiceError(
                "validation_error", f"filters.employment must be one of {sorted(ALLOWED_EMPLOYMENT)}", 422
            )
        clean["employment"] = employment
    if filters.get("workplace") not in (None, ""):
        workplace = str(filters["workplace"]).lower()
        if workplace not in ALLOWED_WORKPLACE:
            raise ServiceError("validation_error", f"filters.workplace must be one of {sorted(ALLOWED_WORKPLACE)}", 422)
        clean["workplace"] = workplace
    if filters.get("easy_apply"):
        clean["easy_apply"] = True
    if filters.get("company_id") not in (None, ""):
        clean["company_id"] = str(filters["company_id"])
    if filters.get("geo_id") not in (None, ""):
        clean["geo_id"] = str(filters["geo_id"])
    return clean


def list_watchlists() -> list[dict[str, Any]]:
    with db() as conn:
        rows = conn.execute("SELECT * FROM watchlists ORDER BY id").fetchall()
    return [watchlist_from_row(row) for row in rows]


def get_watchlist(watchlist_id: int) -> dict[str, Any]:
    with db() as conn:
        row = conn.execute("SELECT * FROM watchlists WHERE id = ?", (int(watchlist_id),)).fetchone()
    if row is None:
        raise NotFoundError("watchlist_not_found", f"watchlist {watchlist_id} not found")
    return watchlist_from_row(row)


def add_watchlist(
    name: str,
    keywords: str,
    location: str | None = "Worldwide",
    geo_id: str | None = None,
    filters: dict[str, Any] | None = None,
    active: bool = True,
) -> dict[str, Any]:
    clean_name = (name or "").strip()
    clean_keywords = (keywords or "").strip()
    if not clean_name:
        raise ServiceError("validation_error", "name is required", 422)
    if not clean_keywords:
        raise ServiceError("validation_error", "keywords is required", 422)
    clean_filters = _normalize_filters(filters)
    with db() as conn:
        cur = conn.execute(
            "INSERT INTO watchlists (name, keywords, location, geo_id, filters_json, active, created_at) "
            "VALUES (?, ?, ?, ?, ?, ?, ?)",
            (
                clean_name,
                clean_keywords,
                (location or "Worldwide").strip() or "Worldwide",
                geo_id,
                json.dumps(clean_filters),
                1 if active else 0,
                now_iso(),
            ),
        )
        row = conn.execute("SELECT * FROM watchlists WHERE id = ?", (cur.lastrowid,)).fetchone()
    return watchlist_from_row(row)


def delete_watchlist(watchlist_id: int) -> None:
    with db() as conn:
        cur = conn.execute("DELETE FROM watchlists WHERE id = ?", (int(watchlist_id),))
        if cur.rowcount == 0:
            raise NotFoundError("watchlist_not_found", f"watchlist {watchlist_id} not found")


def set_watchlist_active(watchlist_id: int, active: bool) -> dict[str, Any]:
    with db() as conn:
        cur = conn.execute(
            "UPDATE watchlists SET active = ? WHERE id = ?", (1 if active else 0, int(watchlist_id))
        )
        if cur.rowcount == 0:
            raise NotFoundError("watchlist_not_found", f"watchlist {watchlist_id} not found")
        row = conn.execute("SELECT * FROM watchlists WHERE id = ?", (int(watchlist_id),)).fetchone()
    return watchlist_from_row(row)


def run_watchlist_by_id(watchlist_id: int, limit_override: int | None = None) -> dict[str, Any]:
    get_watchlist(watchlist_id)
    return run_watchlist(int(watchlist_id), limit_override=limit_override)
