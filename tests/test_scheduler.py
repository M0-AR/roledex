import asyncio
from datetime import datetime, timedelta, timezone

from app import scheduler as sched
from app.config import settings
from app.service.watchlists import add_watchlist


def test_start_is_noop_when_disabled(fresh_db, monkeypatch):
    monkeypatch.setattr(settings, "scheduler_enabled", False)
    sched.start_scheduler()
    assert not sched.scheduler.running


async def test_scheduler_registers_and_stops(fresh_db, monkeypatch):
    monkeypatch.setattr(settings, "scheduler_enabled", True)
    monkeypatch.setattr(settings, "collect_interval_minutes", 15)
    try:
        sched.start_scheduler()
        assert sched.scheduler.running
        jobs = {job.id: job for job in sched.scheduler.get_jobs()}
        assert set(jobs) == {"collect", "export", "retention"}
    finally:
        sched.stop_scheduler()
        await asyncio.sleep(0)
        sched.scheduler.remove_all_jobs()
    assert not sched.scheduler.running


async def test_collect_all_skips_inactive_watchlists(fresh_db):
    add_watchlist(name="Paused", keywords="data engineer", active=False)
    await sched.collect_all()
    from app.db import db

    with db() as conn:
        assert conn.execute("SELECT COUNT(*) FROM collector_runs").fetchone()[0] == 0


async def test_export_daily_writes_yesterday_manifest(fresh_db):
    await sched.export_daily()
    day = (datetime.now(timezone.utc) - timedelta(days=1)).strftime("%Y-%m-%d")
    manifest = settings.days_dir / f"day={day}" / "manifest.json"
    assert manifest.exists()
    assert (settings.days_dir / f"day={day}" / "jobs.parquet").exists()


async def test_retention_sweep_calls_service(fresh_db, monkeypatch):
    called = {}

    def fake_apply_retention(*, actor=None):
        called["actor"] = actor
        return {"counts": {"jobs": 0}, "files": []}

    monkeypatch.setattr(sched.retention, "apply_retention", fake_apply_retention)
    await sched.retention_sweep()
    assert called["actor"] == "scheduler"
