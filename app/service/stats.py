import json
from collections import Counter
from datetime import datetime, timedelta, timezone
from typing import Any

from app.db import db, now_iso
from app.service.quality import compute_quality


def run_to_dict(row: Any) -> dict[str, Any]:
    d = dict(row)
    try:
        d["errors"] = json.loads(d.get("errors") or "[]")
    except (ValueError, TypeError):
        d["errors"] = []
    return d


def list_runs(limit: int = 20) -> list[dict[str, Any]]:
    limit = max(1, min(int(limit or 20), 100))
    with db() as conn:
        rows = conn.execute("SELECT * FROM collector_runs ORDER BY id DESC LIMIT ?", (limit,)).fetchall()
    return [run_to_dict(row) for row in rows]


def get_stats() -> dict[str, Any]:
    now = datetime.now(timezone.utc)
    cutoff_24h = (now - timedelta(hours=24)).strftime("%Y-%m-%dT%H:%M:%SZ")
    cutoff_7d = (now - timedelta(days=7)).strftime("%Y-%m-%dT%H:%M:%SZ")
    with db() as conn:
        total = conn.execute("SELECT COUNT(*) FROM jobs").fetchone()[0]
        active = conn.execute("SELECT COUNT(*) FROM jobs WHERE closed_at IS NULL").fetchone()[0]
        companies = conn.execute("SELECT COUNT(*) FROM companies").fetchone()[0]
        new_24h = conn.execute(
            "SELECT COUNT(*) FROM jobs WHERE first_seen_at >= ?", (cutoff_24h,)
        ).fetchone()[0]
        new_7d = conn.execute(
            "SELECT COUNT(*) FROM jobs WHERE first_seen_at >= ?", (cutoff_7d,)
        ).fetchone()[0]
        closed_7d = conn.execute(
            "SELECT COUNT(*) FROM jobs WHERE closed_at IS NOT NULL AND closed_at >= ?", (cutoff_7d,)
        ).fetchone()[0]
        with_salary = conn.execute(
            "SELECT COUNT(*) FROM jobs WHERE closed_at IS NULL "
            "AND (salary_min IS NOT NULL OR salary_annual_usd_min IS NOT NULL)"
        ).fetchone()[0]
        by_country = [
            {"country_code": row["country_code"], "jobs": row["c"]}
            for row in conn.execute(
                "SELECT country_code, COUNT(*) AS c FROM jobs WHERE closed_at IS NULL "
                "AND country_code IS NOT NULL GROUP BY country_code ORDER BY c DESC, country_code ASC LIMIT 10"
            ).fetchall()
        ]
        top_companies = [
            {"company_name": row["company_name"], "company_slug": row["company_slug"], "jobs": row["c"]}
            for row in conn.execute(
                "SELECT company_name, company_slug, COUNT(*) AS c FROM jobs WHERE closed_at IS NULL "
                "AND company_name IS NOT NULL GROUP BY company_slug, company_name "
                "ORDER BY c DESC, company_name ASC LIMIT 10"
            ).fetchall()
        ]
        skill_rows = conn.execute(
            "SELECT skills FROM jobs WHERE closed_at IS NULL AND skills IS NOT NULL"
        ).fetchall()
        skill_counter: Counter[str] = Counter()
        for row in skill_rows:
            try:
                for skill in json.loads(row["skills"] or "[]"):
                    skill_counter[skill] += 1
            except (ValueError, TypeError):
                continue
        top_skills = [{"skill": skill, "jobs": count} for skill, count in skill_counter.most_common(20)]
        watchlists = [
            {"id": row["id"], "name": row["name"], "active": bool(row["active"]), "last_run_at": row["last_run_at"]}
            for row in conn.execute("SELECT id, name, active, last_run_at FROM watchlists ORDER BY id").fetchall()
        ]
        last_run_row = conn.execute("SELECT * FROM collector_runs ORDER BY id DESC LIMIT 1").fetchone()
        fill = compute_quality(conn, now_iso())["fill"]
    return {
        "total_jobs": total,
        "active_jobs": active,
        "closed_jobs": total - active,
        "companies": companies,
        "new_jobs_24h": new_24h,
        "new_jobs_7d": new_7d,
        "closed_jobs_7d": closed_7d,
        "active_with_salary": with_salary,
        "salary_share": round(100.0 * with_salary / active, 1) if active else 0.0,
        "by_country": by_country,
        "top_companies": top_companies,
        "top_skills": top_skills,
        "fill": fill,
        "watchlists": watchlists,
        "last_run": run_to_dict(last_run_row) if last_run_row else None,
    }
