import copy

from app.config import settings
from app.db import db, now_iso
from app.scheduler import scheduler
from app.service import export as export_service
from app.service import retention as retention_service

DATA_POLICY = {
    "version": "2026-12-20",
    "scope": "public LinkedIn guest job pages indexed by this Roledex instance; account-layer data is simulated locally",
    "source": "public LinkedIn guest jobs endpoints; no logged-in account automation",
    "storage": "local SQLite database and local Parquet/CSV/JSONL files; no cloud database",
    "outbound_network": [
        "LinkedIn guest job pages during collection",
        "configured AI provider when AI tools are called",
        "configured webhook URLs when subscribed events fire",
    ],
    "redaction": {
        "enabled_by_default": bool(settings.redact),
        "replacements": ["[redacted-email]", "[redacted-phone]", "[redacted-profile-url]"],
        "scope": "job descriptions",
    },
    "retention": {
        "jobs": "until deleted by the operator, or automatically after the configured job retention days",
        "job_events": "until deleted by the operator, or automatically after the configured event retention days",
        "credit_events": "until deleted by the operator",
        "webhook_deliveries": "until the endpoint is deleted, or automatically after the configured delivery retention days",
        "exports": "until deleted by the operator, or automatically after the configured export retention days",
    },
    "deletion": (
        "POST /v1/deletions or `roledex delete --from YYYY-MM-DD --to YYYY-MM-DD` removes "
        "jobs whose first_seen_at falls in the range, dependent rows, matching webhook "
        "history and dated export files; every action is recorded in deletion_audit. "
        "Automatic retention runs via POST /v1/retention/run or the scheduled retention job."
    ),
    "deletion_controls": {
        "operator": "POST /v1/deletions with date_from/date_to (inclusive, YYYY-MM-DD)",
        "retention": "POST /v1/retention/run applies configured per-category day limits; 0 disables a category",
        "audit": "GET /v1/deletions lists deletion_audit records",
        "full_wipe": "stop Roledex and remove the configured data directory (data/ by default)",
    },
    "quality": {
        "methodology": "GET /v1/quality reports per-field fill definitions, sample sizes and local-only scope notes",
        "coverage": "fill rates describe the local index only and are not external coverage or quality benchmarks",
    },
    "contact": "the operator of this local instance",
}


def _retention_label(days: int, phrase: str) -> str:
    try:
        value = max(0, int(days or 0))
    except (TypeError, ValueError):
        value = 0
    return f"{value} days, then removed automatically" if value else phrase


def get_data_policy() -> dict:
    policy = copy.deepcopy(DATA_POLICY)
    config = retention_service.retention_settings()
    policy["retention"] = {
        "jobs": _retention_label(
            config["jobs"], "until deleted by the operator or by an operator-selected date range"
        ),
        "job_events": _retention_label(
            config["events"], "until deleted by an operator-selected date range"
        ),
        "credit_events": "until deleted by the operator",
        "webhook_deliveries": _retention_label(
            config["deliveries"], "until the endpoint is deleted"
        ),
        "exports": _retention_label(
            config["exports"], "until deleted by the operator or by an operator-selected date range"
        ),
    }
    policy["retention_days"] = {
        "jobs": config["jobs"],
        "job_events": config["events"],
        "webhook_deliveries": config["deliveries"],
        "exports": config["exports"],
        "retention_interval_minutes": config["retention_interval_minutes"],
    }
    policy["redaction"] = {
        "enabled_by_default": bool(settings.redact),
        "replacements": ["[redacted-email]", "[redacted-phone]", "[redacted-profile-url]"],
        "scope": "job descriptions",
    }
    return policy


def get_status() -> dict:
    with db() as conn:
        jobs = conn.execute("SELECT COUNT(*) FROM jobs").fetchone()[0]
        active_jobs = conn.execute(
            "SELECT COUNT(*) FROM jobs WHERE closed_at IS NULL"
        ).fetchone()[0]
        companies = conn.execute("SELECT COUNT(*) FROM companies").fetchone()[0]
        events = conn.execute("SELECT COUNT(*) FROM job_events").fetchone()[0]
        webhook_endpoints = conn.execute(
            "SELECT COUNT(*) FROM webhook_endpoints"
        ).fetchone()[0]
        webhook_deliveries = conn.execute(
            "SELECT COUNT(*) FROM webhook_deliveries"
        ).fetchone()[0]
        last_run = conn.execute(
            "SELECT id, watchlist_id, finished_at, cards, new_jobs, updated_jobs, errors "
            "FROM collector_runs ORDER BY id DESC LIMIT 1"
        ).fetchone()
    days = export_service.list_days()
    latest = days[-1] if days else None
    return {
        "status": "ok",
        "name": settings.app_name,
        "version": "0.2.0",
        "time": now_iso(),
        "database": {
            "jobs": jobs,
            "active_jobs": active_jobs,
            "companies": companies,
            "job_events": events,
        },
        "dataset": {
            "days": len(days),
            "latest_day": latest.get("day") if latest else None,
            "latest_rows": latest.get("rows") if latest else None,
            "latest_finalized": latest.get("finalized") if latest else None,
        },
        "scheduler": {
            "running": bool(scheduler.running),
            "collect_interval_minutes": settings.collect_interval_minutes,
        },
        "webhooks": {
            "enabled": bool(settings.webhooks_enabled),
            "endpoints": webhook_endpoints,
            "deliveries": webhook_deliveries,
        },
        "last_run": dict(last_run) if last_run else None,
    }
