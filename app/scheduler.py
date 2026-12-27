import asyncio
import logging
from datetime import datetime, timedelta, timezone

from apscheduler.schedulers.asyncio import AsyncIOScheduler
from apscheduler.triggers.cron import CronTrigger
from apscheduler.triggers.interval import IntervalTrigger

from app.config import settings
from app.service import retention, webhooks
from app.service.export import build_daily_export, finalize_due_exports
from app.service.watchlists import list_watchlists, run_watchlist_by_id

log = logging.getLogger("roledex.scheduler")

scheduler = AsyncIOScheduler(timezone="UTC")


async def collect_all() -> None:
    for watchlist in list_watchlists():
        if not watchlist.get("active"):
            continue
        try:
            summary = await asyncio.to_thread(run_watchlist_by_id, watchlist["id"])
            log.info(
                "collect watchlist=%s status=%s cards=%s detail_ok=%s",
                watchlist["id"],
                summary.get("status"),
                summary.get("cards"),
                summary.get("detail_ok"),
            )
        except Exception:
            log.exception("collect failed for watchlist %s", watchlist["id"])


async def export_daily() -> None:
    day = (datetime.now(timezone.utc) - timedelta(days=1)).strftime("%Y-%m-%d")
    try:
        manifest = await asyncio.to_thread(build_daily_export, day)
        log.info("export day=%s rows=%s", day, manifest.get("rows"))
    except Exception:
        log.exception("daily export failed for %s", day)
    try:
        finalized = await asyncio.to_thread(finalize_due_exports)
        for manifest in finalized:
            log.info("finalized day=%s rows=%s", manifest.get("day"), manifest.get("rows"))
        try:
            await asyncio.to_thread(webhooks.drain_outbox)
        except Exception:
            log.exception("dataset.finalized webhook dispatch failed")
    except Exception:
        log.exception("daily finalization failed")


async def retention_sweep() -> None:
    try:
        record = await asyncio.to_thread(retention.apply_retention, actor="scheduler")
        log.info(
            "retention counts=%s files=%s",
            record.get("counts"),
            len(record.get("files") or []),
        )
    except Exception:
        log.exception("retention run failed")


def start_scheduler() -> None:
    if not settings.scheduler_enabled or scheduler.running:
        return
    scheduler.add_job(
        collect_all,
        IntervalTrigger(minutes=settings.collect_interval_minutes),
        id="collect",
        max_instances=1,
        coalesce=True,
        replace_existing=True,
    )
    scheduler.add_job(
        export_daily,
        CronTrigger(hour=settings.export_hour_utc, minute=settings.export_minute_utc),
        id="export",
        max_instances=1,
        coalesce=True,
        replace_existing=True,
    )
    scheduler.add_job(
        retention_sweep,
        IntervalTrigger(minutes=max(1, int(settings.retention_interval_minutes or 1))),
        id="retention",
        max_instances=1,
        coalesce=True,
        replace_existing=True,
    )
    scheduler.start()
    log.info(
        "scheduler started: collect every %s min, export daily at %02d:%02d UTC, retention every %s min",
        settings.collect_interval_minutes,
        settings.export_hour_utc,
        settings.export_minute_utc,
        max(1, int(settings.retention_interval_minutes or 1)),
    )


def stop_scheduler() -> None:
    if scheduler.running:
        scheduler.shutdown(wait=False)
