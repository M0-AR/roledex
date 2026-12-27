import json
import logging
from datetime import datetime, timedelta, timezone
from typing import Any

from app.collector.detail import fetch_detail
from app.collector.http import BlockedError, CollectorError, GuestClient
from app.collector.normalize import (
    make_dedupe_hash,
    normalize_card,
    normalize_detail,
    quality_score,
)
from app.collector.search import fetch_search_page, probe_page_size
from app.config import settings
from app.db import db, now_iso
from app.service import job_events, provenance, webhooks
from app.service.canonical import title_id_for
from app.service.quality import snapshot_quality

log = logging.getLogger("roledex.runner")

DETAIL_COLUMNS = [
    "title",
    "company_id",
    "company_name",
    "company_slug",
    "company_logo_url",
    "location",
    "city",
    "region",
    "country_code",
    "workplace_type",
    "seniority",
    "employment_type",
    "job_functions",
    "industries",
    "industry_ids",
    "posted_at",
    "posted_at_exact",
    "posted_at_precision",
    "description",
    "description_html",
    "salary_raw",
    "salary_min",
    "salary_max",
    "salary_currency",
    "salary_period",
    "salary_annual_usd_min",
    "salary_annual_usd_max",
    "salary_source",
    "applicant_count",
    "applicant_count_capped",
    "applicant_count_early",
    "easy_apply",
    "offsite_apply",
    "skills",
    "detail_status",
]


def _state_get(conn: Any, key: str) -> str | None:
    row = conn.execute("SELECT value FROM collector_state WHERE key = ?", (key,)).fetchone()
    return row["value"] if row else None


def _state_set(conn: Any, key: str, value: Any) -> None:
    conn.execute(
        "INSERT INTO collector_state (key, value) VALUES (?, ?) "
        "ON CONFLICT(key) DO UPDATE SET value = excluded.value",
        (key, str(value)),
    )


def _get_page_size(conn: Any) -> int | None:
    raw = _state_get(conn, "page_size")
    if raw:
        try:
            value = int(raw)
            if value in (10, 25):
                return value
        except ValueError:
            pass
    return None


def _list_field(value: Any) -> list[Any]:
    if not value:
        return []
    if isinstance(value, list):
        return value
    try:
        parsed = json.loads(value)
        return parsed if isinstance(parsed, list) else [value]
    except (ValueError, TypeError):
        return [value]


def _upsert_company(conn: Any, norm: dict[str, Any], now: str) -> None:
    slug = norm.get("company_slug")
    name = norm.get("company_name")
    if not slug:
        return
    conn.execute(
        "INSERT INTO companies (slug, name, logo_url, first_seen_at, last_seen_at) "
        "VALUES (?, ?, ?, ?, ?) "
        "ON CONFLICT(slug) DO UPDATE SET "
        "name = COALESCE(excluded.name, companies.name), "
        "logo_url = COALESCE(companies.logo_url, excluded.logo_url), "
        "last_seen_at = excluded.last_seen_at",
        (slug, name, norm.get("company_logo_url"), now, now),
    )


def _upsert_card(conn: Any, card: dict[str, Any], now: str) -> dict[str, Any]:
    norm = normalize_card(card)
    job_id = norm["job_id"]
    precision = "exact" if norm.get("posted_at_exact") else ("day" if norm.get("posted_at") else None)
    existing = conn.execute(
        "SELECT * FROM jobs WHERE job_id = ?", (job_id,)
    ).fetchone()
    before = dict(existing) if existing else None
    if existing:
        conn.execute(
            "UPDATE jobs SET "
            "title = COALESCE(?, title), company_id = COALESCE(?, company_id), "
            "company_name = COALESCE(?, company_name), company_slug = COALESCE(?, company_slug), "
            "company_logo_url = COALESCE(?, company_logo_url), location = COALESCE(?, location), "
            "city = COALESCE(?, city), region = COALESCE(?, region), "
            "country_code = COALESCE(?, country_code), workplace_type = COALESCE(?, workplace_type), "
            "posted_at = COALESCE(?, posted_at), posted_at_exact = COALESCE(?, posted_at_exact), "
            "posted_at_precision = COALESCE(?, posted_at_precision), "
            "last_seen_at = ?, "
            "detail_status = CASE WHEN closed_at IS NOT NULL THEN 'card' ELSE detail_status END, "
            "detail_fetched_at = CASE WHEN closed_at IS NOT NULL THEN NULL ELSE detail_fetched_at END, "
            "closed_at = NULL "
            "WHERE job_id = ?",
            (
                norm["title"], norm["company_id"], norm["company_name"], norm["company_slug"],
                norm["company_logo_url"], norm["location"], norm["city"], norm["region"],
                norm["country_code"], norm["workplace_type"], norm["posted_at"],
                norm["posted_at_exact"], precision, now, job_id,
            ),
        )
        after = dict(conn.execute("SELECT * FROM jobs WHERE job_id = ?", (job_id,)).fetchone())
        event = "job.reopened" if before.get("closed_at") and not after.get("closed_at") else "job.updated"
        job_events.record_diff(conn, before, after, event)
        is_new = False
    else:
        conn.execute(
            "INSERT INTO jobs (job_id, title, company_id, company_name, company_slug, company_logo_url, "
            "location, city, region, country_code, workplace_type, seniority, posted_at, posted_at_exact, "
            "posted_at_precision, detail_status, source, first_seen_at, last_seen_at) "
            "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
            (
                job_id, norm["title"], norm["company_id"], norm["company_name"], norm["company_slug"],
                norm["company_logo_url"], norm["location"], norm["city"], norm["region"],
                norm["country_code"], norm["workplace_type"], norm["seniority"], norm["posted_at"],
                norm["posted_at_exact"], precision, "card", "search", now, now,
            ),
        )
        after = dict(conn.execute("SELECT * FROM jobs WHERE job_id = ?", (job_id,)).fetchone())
        job_events.record(conn, job_id, "job.created", job_events.diff_rows({}, after), observed_at=now)
        is_new = True
    provenance.record_card_observed(conn, job_id, now)
    _upsert_company(conn, norm, now)
    return {"job_id": job_id, "is_new": is_new}


def _detail_candidates(conn: Any, limit: int) -> list[int]:
    cutoff = (
        datetime.now(timezone.utc) - timedelta(days=settings.detail_refresh_days)
    ).isoformat(timespec="seconds").replace("+00:00", "Z")
    rows = conn.execute(
        "SELECT job_id FROM jobs "
        "WHERE closed_at IS NULL AND (detail_fetched_at IS NULL OR detail_fetched_at < ?) "
        "ORDER BY CASE WHEN detail_status IN ('card', 'minimal') OR detail_status IS NULL THEN 0 ELSE 1 END, "
        "COALESCE(detail_fetched_at, '') ASC LIMIT ?",
        (cutoff, limit),
    ).fetchall()
    return [row["job_id"] for row in rows]


def _apply_detail(
    conn: Any,
    job_id: int,
    fields: dict[str, Any],
    now: str,
    *,
    parsed: dict[str, Any] | None = None,
    recovery: bool = False,
) -> None:
    before_row = conn.execute("SELECT * FROM jobs WHERE job_id = ?", (job_id,)).fetchone()
    before = dict(before_row) if before_row else None
    sets = ", ".join(f"{col} = COALESCE(?, {col})" for col in DETAIL_COLUMNS)
    values = [fields.get(col) for col in DETAIL_COLUMNS]
    conn.execute(
        f"UPDATE jobs SET {sets}, "
        "posted_at_precision = CASE WHEN posted_at_exact LIKE '%T%' THEN 'exact' "
        "WHEN posted_at GLOB '[0-9][0-9][0-9][0-9]-[0-9][0-9]-[0-9][0-9]' THEN 'day' "
        "WHEN posted_at GLOB '[0-9][0-9][0-9][0-9]-[0-9][0-9]' THEN 'month' "
        "ELSE posted_at_precision END, "
        "detail_fetched_at = ?, fetched_at = ? WHERE job_id = ?",
        (*values, now, now, job_id),
    )
    if before is not None:
        after_row = conn.execute("SELECT * FROM jobs WHERE job_id = ?", (job_id,)).fetchone()
        if after_row is not None:
            job_events.record_diff(conn, before, dict(after_row), "job.updated")
    if parsed is not None:
        provenance.record_detail_observed(
            conn, job_id, parsed, now, recovery=recovery
        )


def _refresh_derived(conn: Any, job_ids: list[int]) -> None:
    for job_id in dict.fromkeys(job_ids):
        row = conn.execute("SELECT * FROM jobs WHERE job_id = ?", (job_id,)).fetchone()
        if row is None:
            continue
        data = dict(row)
        dedupe = make_dedupe_hash(
            data.get("company_slug") or data.get("company_name"),
            data.get("title"),
            data.get("city") or data.get("location"),
        )
        repost_of = data.get("repost_of")
        if data.get("closed_at") is None:
            prior = conn.execute(
                "SELECT job_id FROM jobs WHERE dedupe_hash = ? AND job_id != ? AND closed_at IS NOT NULL "
                "ORDER BY closed_at DESC LIMIT 1",
                (dedupe, job_id),
            ).fetchone()
            repost_of = prior["job_id"] if prior else None
        score_fields = {
            "title": data.get("title"),
            "company_name": data.get("company_name"),
            "location": data.get("location"),
            "description": data.get("description"),
            "posted_at": data.get("posted_at"),
            "salary_min": data.get("salary_min"),
            "seniority": data.get("seniority"),
            "employment_type": data.get("employment_type"),
            "job_functions": _list_field(data.get("job_functions")),
            "skills": _list_field(data.get("skills")),
        }
        conn.execute(
            "UPDATE jobs SET dedupe_hash = ?, repost_of = ?, quality_score = ?, title_id = ? WHERE job_id = ?",
            (dedupe, repost_of, quality_score(score_fields), title_id_for(data.get("title")), job_id),
        )


def _dispatch_outbox() -> None:
    try:
        webhooks.drain_outbox()
    except Exception:
        log.exception("webhook outbox dispatch failed")


def recover_job(job_id: int, client: GuestClient | None = None) -> dict[str, Any]:
    job_id = int(job_id)
    own_client = client is None
    client = client or GuestClient()
    result: dict[str, Any] = {}
    try:
        parsed = fetch_detail(client, job_id)
        with db() as conn:
            now = now_iso()
            if parsed.get("closed"):
                existing = conn.execute("SELECT * FROM jobs WHERE job_id = ?", (job_id,)).fetchone()
                if existing:
                    cur = conn.execute(
                        "UPDATE jobs SET closed_at = ?, detail_status = 'closed', detail_fetched_at = ?, "
                        "fetched_at = ? WHERE job_id = ? AND closed_at IS NULL",
                        (now, now, now, job_id),
                    )
                    if cur.rowcount:
                        after = conn.execute(
                            "SELECT * FROM jobs WHERE job_id = ?", (job_id,)
                        ).fetchone()
                        if after is not None:
                            job_events.record_diff(
                                conn, dict(existing), dict(after), "job.closed"
                            )
                    provenance.touch_observed(conn, job_id, now)
                    _refresh_derived(conn, [job_id])
                result = {"job_id": job_id, "status": "closed", "created": False}
            else:
                fields = normalize_detail(parsed, redact=settings.redact)
                existing = conn.execute("SELECT * FROM jobs WHERE job_id = ?", (job_id,)).fetchone()
                before = dict(existing) if existing else None
                if existing:
                    conn.execute("UPDATE jobs SET closed_at = NULL WHERE job_id = ?", (job_id,))
                    _apply_detail(
                        conn, job_id, fields, now, parsed=parsed, recovery=True
                    )
                    conn.execute("UPDATE jobs SET source = 'id' WHERE job_id = ?", (job_id,))
                    after = dict(conn.execute("SELECT * FROM jobs WHERE job_id = ?", (job_id,)).fetchone())
                    if before.get("closed_at") and not after.get("closed_at"):
                        job_events.record_diff(conn, before, after, "job.reopened")
                    elif before.get("source") != after.get("source"):
                        job_events.record(
                            conn,
                            job_id,
                            "job.recovered",
                            {"source": {"from": before.get("source"), "to": after.get("source")}},
                            observed_at=now,
                        )
                    created = False
                else:
                    posted_exact = fields.get("posted_at_exact")
                    precision = "exact" if posted_exact else ("day" if fields.get("posted_at") else None)
                    columns = [
                        "job_id",
                        *DETAIL_COLUMNS,
                        "posted_at_precision",
                        "source",
                        "first_seen_at",
                        "last_seen_at",
                        "detail_fetched_at",
                        "fetched_at",
                    ]
                    values = [
                        job_id,
                        *(fields.get(col) for col in DETAIL_COLUMNS),
                        precision,
                        "id",
                        now,
                        now,
                        now,
                        now,
                    ]
                    conn.execute(
                        f"INSERT INTO jobs ({', '.join(columns)}) VALUES ({', '.join('?' for _ in columns)})",
                        values,
                    )
                    after = dict(conn.execute("SELECT * FROM jobs WHERE job_id = ?", (job_id,)).fetchone())
                    job_events.record(
                        conn, job_id, "job.created", job_events.diff_rows({}, after), observed_at=now
                    )
                    provenance.record_detail_observed(
                        conn, job_id, parsed, now, recovery=True
                    )
                    created = True
                _upsert_company(conn, fields, now)
                _refresh_derived(conn, [job_id])
                result = {
                    "job_id": job_id,
                    "status": "ok",
                    "created": created,
                    "title": fields.get("title"),
                    "company_slug": fields.get("company_slug"),
                }
        _dispatch_outbox()
        return result
    finally:
        if own_client:
            client.close()


def run_watchlist(
    watchlist_id: int,
    limit_override: int | None = None,
    client: GuestClient | None = None,
) -> dict[str, Any]:
    started = now_iso()
    own_client = client is None
    client = client or GuestClient()
    max_cards = limit_override or settings.max_jobs_per_run
    max_pages = settings.max_pages_per_run
    summary: dict[str, Any] = {
        "watchlist_id": watchlist_id,
        "pages": 0,
        "cards": 0,
        "new_jobs": 0,
        "updated_jobs": 0,
        "detail_ok": 0,
        "detail_closed": 0,
        "page_size": None,
        "errors": [],
    }
    try:
        with db() as conn:
            row = conn.execute("SELECT * FROM watchlists WHERE id = ?", (watchlist_id,)).fetchone()
            if row is None:
                raise ValueError(f"watchlist {watchlist_id} not found")
            watchlist = dict(row)
            if not watchlist.get("active"):
                summary["errors"].append("watchlist inactive")
                return summary
            filters = json.loads(watchlist.get("filters_json") or "{}") or {}
            touched_ids: list[int] = []
            try:
                page_size = _get_page_size(conn)
                if page_size is None:
                    page_size = probe_page_size(
                        client, watchlist["keywords"], watchlist["location"],
                        watchlist["geo_id"], filters,
                    )
                    _state_set(conn, "page_size", page_size)
                summary["page_size"] = page_size

                cards: list[dict[str, Any]] = []
                seen_ids: set[str] = set()
                start = 0
                while summary["pages"] < max_pages and len(cards) < max_cards:
                    page_cards = fetch_search_page(
                        client, watchlist["keywords"], watchlist["location"],
                        watchlist["geo_id"], filters, start,
                    )
                    if not page_cards:
                        break
                    summary["pages"] += 1
                    for card in page_cards:
                        if card["job_id"] in seen_ids:
                            continue
                        seen_ids.add(card["job_id"])
                        cards.append(card)
                        if len(cards) >= max_cards:
                            break
                    if len(page_cards) < page_size:
                        break
                    start += page_size

                now = now_iso()
                for card in cards:
                    result = _upsert_card(conn, card, now)
                    summary["cards"] += 1
                    touched_ids.append(result["job_id"])
                    if result["is_new"]:
                        summary["new_jobs"] += 1
                    else:
                        summary["updated_jobs"] += 1

                for job_id in _detail_candidates(conn, settings.detail_budget_per_run):
                    parsed = fetch_detail(client, job_id)
                    if parsed.get("closed"):
                        stamp = now_iso()
                        before_row = conn.execute(
                            "SELECT * FROM jobs WHERE job_id = ?", (job_id,)
                        ).fetchone()
                        cur = conn.execute(
                            "UPDATE jobs SET closed_at = ?, detail_status = 'closed', detail_fetched_at = ?, "
                            "fetched_at = ? WHERE job_id = ? AND closed_at IS NULL",
                            (stamp, stamp, stamp, job_id),
                        )
                        if cur.rowcount and before_row is not None:
                            after_row = conn.execute(
                                "SELECT * FROM jobs WHERE job_id = ?", (job_id,)
                            ).fetchone()
                            if after_row is not None:
                                job_events.record_diff(
                                    conn, dict(before_row), dict(after_row), "job.closed"
                                )
                        provenance.touch_observed(conn, job_id, stamp)
                        summary["detail_closed"] += 1
                        touched_ids.append(job_id)
                        continue
                    fields = normalize_detail(parsed, redact=settings.redact)
                    _apply_detail(conn, job_id, fields, now_iso(), parsed=parsed)
                    summary["detail_ok"] += 1
                    touched_ids.append(job_id)
            except BlockedError as exc:
                summary["errors"].append(f"blocked: {exc}")
            except CollectorError as exc:
                summary["errors"].append(str(exc))

            _refresh_derived(conn, touched_ids)
            finished = now_iso()
            cur = conn.execute(
                "INSERT INTO collector_runs (watchlist_id, started_at, finished_at, pages, cards, new_jobs, "
                "updated_jobs, detail_ok, detail_closed, status_2xx, status_429, status_999, status_403, errors) "
                "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
                (
                    watchlist_id, started, finished, summary["pages"], summary["cards"],
                    summary["new_jobs"], summary["updated_jobs"], summary["detail_ok"],
                    summary["detail_closed"], client.stats["2xx"], client.stats["429"],
                    client.stats["999"], client.stats["403"],
                    json.dumps(summary["errors"]) if summary["errors"] else None,
                ),
            )
            summary["run_id"] = cur.lastrowid
            conn.execute("UPDATE watchlists SET last_run_at = ? WHERE id = ?", (finished, watchlist_id))
            summary["quality"] = snapshot_quality(conn, finished)
            webhooks.enqueue_in_conn(
                conn,
                "watchlist.run.completed",
                {
                    "watchlist_id": watchlist_id,
                    "run_id": summary.get("run_id"),
                    "summary": summary,
                },
                key=f"watchlist_run:{summary.get('run_id')}",
            )
        _dispatch_outbox()
    finally:
        summary["status"] = dict(client.stats)
        if own_client:
            client.close()
    return summary
