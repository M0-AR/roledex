import json
import re
import shutil
from datetime import date, datetime, timedelta, timezone
from pathlib import Path
from typing import Any

from app.config import settings
from app.db import db, now_iso
from app.service.errors import ServiceError

DAY_RE = re.compile(r"^\d{4}-\d{2}-\d{2}$")


def _parse_time(value: str | datetime | None) -> datetime:
    if isinstance(value, datetime):
        moment = value
    else:
        moment = datetime.fromisoformat(str(value or now_iso()).replace("Z", "+00:00"))
    if moment.tzinfo is None:
        moment = moment.replace(tzinfo=timezone.utc)
    return moment.astimezone(timezone.utc)


def _iso(moment: datetime) -> str:
    return moment.astimezone(timezone.utc).isoformat(timespec="seconds").replace("+00:00", "Z")


def _validate_day(value: str | None, name: str) -> str | None:
    if value is None:
        return None
    text = str(value).strip()
    if not text:
        return None
    if not DAY_RE.match(text):
        raise ServiceError("validation_error", f"{name} must be YYYY-MM-DD", 422)
    try:
        date.fromisoformat(text)
    except ValueError as exc:
        raise ServiceError("validation_error", f"{name} must be a valid date", 422) from exc
    return text


def _days(value: Any) -> int:
    try:
        return max(0, int(value or 0))
    except (TypeError, ValueError):
        return 0


def retention_settings() -> dict[str, int]:
    jobs = _days(settings.job_retention_days)
    events = _days(settings.job_event_retention_days)
    deliveries = _days(settings.webhook_delivery_retention_days)
    exports = _days(settings.export_retention_days)
    return {
        "job_retention_days": jobs,
        "job_event_retention_days": events,
        "webhook_delivery_retention_days": deliveries,
        "export_retention_days": exports,
        "retention_interval_minutes": max(1, int(settings.retention_interval_minutes or 1)),
        "jobs": jobs,
        "events": events,
        "deliveries": deliveries,
        "exports": exports,
    }


def _parse_json(raw: Any, fallback: Any) -> Any:
    if not raw:
        return fallback
    try:
        return json.loads(raw)
    except (TypeError, ValueError):
        return fallback


def audit_from_row(row: Any) -> dict[str, Any]:
    item = dict(row)
    return {
        "id": item["id"],
        "action": item["action"],
        "actor": item.get("actor"),
        "date_from": item.get("date_from"),
        "date_to": item.get("date_to"),
        "counts": _parse_json(item.get("counts_json"), {}),
        "files": _parse_json(item.get("files_json"), []),
        "details": _parse_json(item.get("details_json"), {}),
        "created_at": item.get("created_at"),
    }


def _insert_audit(
    conn: Any,
    action: str,
    actor: str | None,
    date_from: str | None,
    date_to: str | None,
    counts: dict[str, Any],
    files: list[str],
    details: dict[str, Any],
    created_at: str,
) -> dict[str, Any]:
    cur = conn.execute(
        "INSERT INTO deletion_audit "
        "(action, actor, date_from, date_to, counts_json, files_json, details_json, created_at) "
        "VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
        (
            action,
            actor or "operator",
            date_from,
            date_to,
            json.dumps(counts, ensure_ascii=False),
            json.dumps(files, ensure_ascii=False),
            json.dumps(details, ensure_ascii=False),
            created_at,
        ),
    )
    row = conn.execute(
        "SELECT * FROM deletion_audit WHERE id = ?", (cur.lastrowid,)
    ).fetchone()
    return audit_from_row(row)


def list_deletions(limit: int = 50, offset: int = 0) -> dict[str, Any]:
    limit = max(1, min(int(limit or 50), 200))
    offset = max(0, int(offset or 0))
    with db() as conn:
        total = conn.execute("SELECT COUNT(*) FROM deletion_audit").fetchone()[0]
        rows = conn.execute(
            "SELECT * FROM deletion_audit ORDER BY id DESC LIMIT ? OFFSET ?",
            (limit, offset),
        ).fetchall()
    return {
        "total": total,
        "limit": limit,
        "offset": offset,
        "data": [audit_from_row(row) for row in rows],
    }


def last_retention_run() -> dict[str, Any] | None:
    with db() as conn:
        row = conn.execute(
            "SELECT * FROM deletion_audit WHERE action = 'retention' ORDER BY id DESC LIMIT 1"
        ).fetchone()
    return audit_from_row(row) if row is not None else None


def get_retention_status() -> dict[str, Any]:
    config = retention_settings()
    return {
        **config,
        "settings": config,
        "policy": config,
        "last_run": last_retention_run(),
    }


def _chunks(values: list[int], size: int = 500):
    for start in range(0, len(values), size):
        yield values[start : start + size]


def _delete_ids(conn: Any, table: str, ids: list[int]) -> int:
    unique = sorted({int(value) for value in ids})
    deleted = 0
    for chunk in _chunks(unique):
        marks = ", ".join("?" for _ in chunk)
        cur = conn.execute(f"DELETE FROM {table} WHERE id IN ({marks})", chunk)
        deleted += cur.rowcount
    return deleted


def _date_range_condition(
    column: str,
    date_from: str | None,
    date_to: str | None,
    params: list[Any],
) -> str | None:
    clauses: list[str] = []
    if date_from:
        clauses.append(f"{column} >= ?")
        params.append(date_from)
    if date_to:
        clauses.append(f"{column} <= ?")
        params.append(date_to)
    return " AND ".join(clauses) if clauses else None


def _job_ids_in_range(
    conn: Any, date_from: str | None, date_to: str | None
) -> list[int]:
    params: list[Any] = []
    clause = _date_range_condition(
        "substr(COALESCE(NULLIF(first_seen_at, ''), last_seen_at, ''), 1, 10)",
        date_from,
        date_to,
        params,
    )
    where = f" WHERE {clause}" if clause else ""
    rows = conn.execute(f"SELECT job_id FROM jobs{where}", params).fetchall()
    return [int(row["job_id"]) for row in rows]


def _job_ids_last_seen_before(conn: Any, cutoff_iso: str) -> list[int]:
    rows = conn.execute(
        "SELECT job_id FROM jobs "
        "WHERE COALESCE(NULLIF(last_seen_at, ''), first_seen_at, '') < ?",
        (cutoff_iso,),
    ).fetchall()
    return [int(row["job_id"]) for row in rows]


def _purge_jobs(
    conn: Any,
    job_ids: list[int],
    date_from: str | None = None,
    date_to: str | None = None,
) -> dict[str, int]:
    counts = {
        "jobs": 0,
        "job_provenance": 0,
        "job_events": 0,
        "leads": 0,
        "saved_jobs": 0,
    }
    ids = sorted({int(value) for value in job_ids})
    if ids:
        marks = ", ".join("?" for _ in ids)
        counts["job_provenance"] = conn.execute(
            f"SELECT COUNT(*) FROM job_provenance WHERE job_id IN ({marks})", ids
        ).fetchone()[0]
        conn.execute(f"DELETE FROM job_provenance WHERE job_id IN ({marks})", ids)
        counts["job_events"] = conn.execute(
            f"SELECT COUNT(*) FROM job_events WHERE job_id IN ({marks})", ids
        ).fetchone()[0]
        conn.execute(f"DELETE FROM job_events WHERE job_id IN ({marks})", ids)
        counts["leads"] = conn.execute(
            f"SELECT COUNT(*) FROM leads WHERE job_id IN ({marks})", ids
        ).fetchone()[0]
        conn.execute(f"DELETE FROM leads WHERE job_id IN ({marks})", ids)
        counts["saved_jobs"] = conn.execute(
            f"SELECT COUNT(*) FROM account_saved_jobs WHERE job_id IN ({marks})", ids
        ).fetchone()[0]
        conn.execute(f"DELETE FROM account_saved_jobs WHERE job_id IN ({marks})", ids)
        counts["jobs"] = conn.execute(
            f"SELECT COUNT(*) FROM jobs WHERE job_id IN ({marks})", ids
        ).fetchone()[0]
        conn.execute(f"DELETE FROM jobs WHERE job_id IN ({marks})", ids)
    if date_from or date_to:
        for table, column, key in (
            ("job_events", "observed_at", "job_events"),
            ("leads", "created_at", "leads"),
        ):
            params: list[Any] = []
            clause = _date_range_condition(
                f"substr(COALESCE({column}, ''), 1, 10)", date_from, date_to, params
            )
            if clause:
                extra = conn.execute(
                    f"SELECT COUNT(*) FROM {table} WHERE {clause}", params
                ).fetchone()[0]
                if extra:
                    conn.execute(f"DELETE FROM {table} WHERE {clause}", params)
                    counts[key] += extra
    return counts


def _payload_job_id(raw: Any) -> int | None:
    payload = _parse_json(raw, None)
    if not isinstance(payload, dict):
        return None
    data = payload.get("data")
    value = data.get("job_id") if isinstance(data, dict) else payload.get("job_id")
    if value is None or isinstance(value, bool):
        return None
    try:
        return int(value)
    except (TypeError, ValueError):
        return None


def _matching_webhook_ids(
    conn: Any,
    table: str,
    job_ids: set[int],
    *,
    date_from: str | None = None,
    date_to: str | None = None,
    cutoff_iso: str | None = None,
    processed_only: bool = False,
) -> list[int]:
    if table == "webhook_outbox":
        rows = conn.execute(
            "SELECT id, created_at, processed_at, payload_json FROM webhook_outbox"
        ).fetchall()
    else:
        rows = conn.execute(
            "SELECT id, created_at, payload_json FROM webhook_deliveries"
        ).fetchall()
    matched: list[int] = []
    for row in rows:
        if table == "webhook_outbox" and processed_only and row["processed_at"] is None:
            continue
        day = str(row["created_at"] or "")[:10]
        matched_date = False
        if date_from or date_to:
            matched_date = bool(day) and (
                (not date_from or day >= date_from) and (not date_to or day <= date_to)
            )
        elif cutoff_iso:
            matched_date = bool(row["created_at"]) and row["created_at"] < cutoff_iso
        if matched_date or _payload_job_id(row["payload_json"]) in job_ids:
            matched.append(int(row["id"]))
    return matched


def _delete_webhook_rows(conn: Any, table: str, ids: list[int]) -> int:
    return _delete_ids(conn, table, ids)


def _remove_paths(paths: list[Path]) -> tuple[list[str], list[dict[str, str]], int, int]:
    deleted: list[str] = []
    errors: list[dict[str, str]] = []
    day_dirs = 0
    files = 0
    for path in sorted(set(paths)):
        try:
            if path.is_dir():
                shutil.rmtree(path)
                day_dirs += 1
            elif path.exists():
                path.unlink()
                files += 1
            else:
                continue
            deleted.append(str(path))
        except OSError as exc:
            errors.append({"path": str(path), "error": str(exc)})
    return deleted, errors, day_dirs, files


def _export_day_dirs_between(
    date_from: str | None, date_to: str | None
) -> list[Path]:
    base = settings.days_dir
    if not base.exists():
        return []
    out: list[Path] = []
    for path in base.glob("day=*"):
        day = path.name.split("=", 1)[1]
        if not DAY_RE.match(day):
            continue
        try:
            date.fromisoformat(day)
        except ValueError:
            continue
        if date_from and day < date_from:
            continue
        if date_to and day > date_to:
            continue
        out.append(path)
    return out


def _export_day_dirs_before(cutoff_day: str) -> list[Path]:
    base = settings.days_dir
    if not base.exists():
        return []
    out: list[Path] = []
    for path in base.glob("day=*"):
        day = path.name.split("=", 1)[1]
        if not DAY_RE.match(day):
            continue
        if day < cutoff_day:
            out.append(path)
    return out


def _slice_files_between(date_from: str | None, date_to: str | None) -> list[Path]:
    base = settings.exports_dir
    if not base.exists():
        return []
    out: list[Path] = []
    for path in base.iterdir():
        if not path.is_file():
            continue
        day = datetime.fromtimestamp(path.stat().st_mtime, tz=timezone.utc).date().isoformat()
        if date_from and day < date_from:
            continue
        if date_to and day > date_to:
            continue
        out.append(path)
    return out


def _slice_files_before(cutoff_day: str) -> list[Path]:
    base = settings.exports_dir
    if not base.exists():
        return []
    out: list[Path] = []
    for path in base.iterdir():
        if not path.is_file():
            continue
        day = datetime.fromtimestamp(path.stat().st_mtime, tz=timezone.utc).date().isoformat()
        if day < cutoff_day:
            out.append(path)
    return out


def delete_range(
    date_from: str | None = None,
    date_to: str | None = None,
    *,
    actor: str | None = None,
) -> dict[str, Any]:
    start = _validate_day(date_from, "date_from")
    end = _validate_day(date_to, "date_to")
    if not start and not end:
        raise ServiceError(
            "validation_error", "date_from or date_to is required", 422
        )
    if start and end and start > end:
        raise ServiceError(
            "validation_error", "date_from must be before date_to", 422
        )
    stamp = now_iso()
    actor_name = (actor or "operator").strip() or "operator"
    with db() as conn:
        job_ids = _job_ids_in_range(conn, start, end)
        counts = _purge_jobs(conn, job_ids, start, end)
        job_set = set(job_ids)
        delivery_ids = _matching_webhook_ids(
            conn, "webhook_deliveries", job_set, date_from=start, date_to=end
        )
        outbox_ids = _matching_webhook_ids(
            conn, "webhook_outbox", job_set, date_from=start, date_to=end
        )
        counts["webhook_deliveries"] = _delete_webhook_rows(
            conn, "webhook_deliveries", delivery_ids
        )
        counts["webhook_outbox"] = _delete_webhook_rows(
            conn, "webhook_outbox", outbox_ids
        )
        paths = _export_day_dirs_between(start, end) + _slice_files_between(start, end)
        files, errors, day_dirs, file_count = _remove_paths(paths)
        counts["exports"] = day_dirs
        counts["export_files"] = file_count
        details: dict[str, Any] = {
            "criteria": "jobs first_seen_at in range; dependent rows, webhooks and dated exports removed",
            "job_ids": job_ids[:200],
            "job_ids_truncated": len(job_ids) > 200,
            "deleted_at": stamp,
        }
        if errors:
            details["file_errors"] = errors
        record = _insert_audit(
            conn,
            "delete_range",
            actor_name,
            start,
            end,
            counts,
            files,
            details,
            stamp,
        )
    record["deleted"] = counts
    return record


def apply_retention(
    now: str | datetime | None = None,
    *,
    actor: str | None = None,
) -> dict[str, Any]:
    moment = _parse_time(now)
    stamp = _iso(moment)
    config = retention_settings()
    actor_name = (actor or "scheduler").strip() or "scheduler"
    counts: dict[str, Any] = {
        "jobs": 0,
        "job_provenance": 0,
        "job_events": 0,
        "leads": 0,
        "saved_jobs": 0,
        "webhook_deliveries": 0,
        "webhook_outbox": 0,
        "exports": 0,
        "export_files": 0,
    }
    files: list[str] = []
    errors: list[dict[str, str]] = []
    with db() as conn:
        job_ids: list[int] = []
        if config["job_retention_days"]:
            cutoff = _iso(moment - timedelta(days=config["job_retention_days"]))
            job_ids = _job_ids_last_seen_before(conn, cutoff)
            counts.update(_purge_jobs(conn, job_ids))
            old_jobs = set(job_ids)
            if old_jobs:
                delivery_ids = _matching_webhook_ids(
                    conn, "webhook_deliveries", old_jobs
                )
                outbox_ids = _matching_webhook_ids(conn, "webhook_outbox", old_jobs)
                counts["webhook_deliveries"] += _delete_webhook_rows(
                    conn, "webhook_deliveries", delivery_ids
                )
                counts["webhook_outbox"] += _delete_webhook_rows(
                    conn, "webhook_outbox", outbox_ids
                )
        if config["job_event_retention_days"]:
            cutoff = _iso(moment - timedelta(days=config["job_event_retention_days"]))
            rows = conn.execute(
                "SELECT id FROM job_events WHERE observed_at < ?", (cutoff,)
            ).fetchall()
            event_ids = [int(row["id"]) for row in rows]
            counts["job_events"] += _delete_ids(conn, "job_events", event_ids)
        if config["webhook_delivery_retention_days"]:
            cutoff = _iso(
                moment - timedelta(days=config["webhook_delivery_retention_days"])
            )
            matched_deliveries = _matching_webhook_ids(
                conn, "webhook_deliveries", set(), cutoff_iso=cutoff
            )
            counts["webhook_deliveries"] += _delete_webhook_rows(
                conn, "webhook_deliveries", matched_deliveries
            )
            matched_outbox = _matching_webhook_ids(
                conn,
                "webhook_outbox",
                set(),
                cutoff_iso=cutoff,
                processed_only=True,
            )
            counts["webhook_outbox"] += _delete_webhook_rows(
                conn, "webhook_outbox", matched_outbox
            )
        if config["export_retention_days"]:
            cutoff_day = (
                moment.date() - timedelta(days=config["export_retention_days"])
            ).isoformat()
            paths = _export_day_dirs_before(cutoff_day) + _slice_files_before(cutoff_day)
            deleted_files, errors, day_dirs, file_count = _remove_paths(paths)
            files = deleted_files
            counts["exports"] = day_dirs
            counts["export_files"] = file_count
        details: dict[str, Any] = {
            "criteria": "cutoffs computed from configured retention days; 0 disables a category",
            "cutoffs": {
                "jobs_before": _iso(moment - timedelta(days=config["jobs"]))
                if config["jobs"]
                else None,
                "job_events_before": _iso(moment - timedelta(days=config["events"]))
                if config["events"]
                else None,
                "webhook_deliveries_before": _iso(
                    moment - timedelta(days=config["deliveries"])
                )
                if config["deliveries"]
                else None,
                "exports_before_day": (
                    moment.date() - timedelta(days=config["exports"])
                ).isoformat()
                if config["exports"]
                else None,
            },
            "deleted_at": stamp,
            "job_ids": job_ids[:200],
            "job_ids_truncated": len(job_ids) > 200,
        }
        if errors:
            details["file_errors"] = errors
        record = _insert_audit(
            conn,
            "retention",
            actor_name,
            None,
            None,
            counts,
            files,
            details,
            stamp,
        )
    record["deleted"] = counts
    return record
