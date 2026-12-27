import json
from typing import Any

from app.db import db, now_iso

QUALITY_FIELDS = [
    "title",
    "company_name",
    "location",
    "description",
    "posted_at",
    "salary_min",
    "seniority",
    "employment_type",
    "job_functions",
    "skills",
]

FIELD_DEFINITIONS = {
    "title": {
        "definition": "Job title is present and non-empty.",
        "filled_when": "title is not null and trim(title) != ''",
    },
    "company_name": {
        "definition": "Hiring company name is present and non-empty.",
        "filled_when": "company_name is not null and trim(company_name) != ''",
    },
    "location": {
        "definition": "Display location is present and non-empty.",
        "filled_when": "location is not null and trim(location) != ''",
    },
    "description": {
        "definition": "Job description text is present and non-empty.",
        "filled_when": "description is not null and trim(description) != ''",
    },
    "posted_at": {
        "definition": "Posting timestamp or date is present and non-empty.",
        "filled_when": "posted_at is not null and trim(posted_at) != ''",
    },
    "salary_min": {
        "definition": "Minimum salary value was extracted as a numeric value.",
        "filled_when": "salary_min is not null",
    },
    "seniority": {
        "definition": "Seniority level is present and non-empty.",
        "filled_when": "seniority is not null and trim(seniority) != ''",
    },
    "employment_type": {
        "definition": "Employment type is present and non-empty.",
        "filled_when": "employment_type is not null and trim(employment_type) != ''",
    },
    "job_functions": {
        "definition": "At least one normalized job function is stored.",
        "filled_when": "job_functions is not null and job_functions not in ('', '[]')",
    },
    "skills": {
        "definition": "At least one normalized skill is stored.",
        "filled_when": "skills is not null and skills not in ('', '[]')",
    },
}

METHODOLOGY = {
    "version": "1.0",
    "scope": (
        "Completeness of the local Roledex job index only. Rates describe this "
        "instance at snapshot time and are not external market coverage, quality, "
        "or benchmark claims."
    ),
    "population": "All jobs currently stored in the local SQLite jobs table at snapshot time.",
    "sample_size_definition": (
        "total_jobs is the denominator for every field and is reported as sample_size."
    ),
    "fill_rate_definition": (
        "Percentage of jobs in the population where the field is filled, rounded to "
        "one decimal place: 100 * filled_jobs / total_jobs; 0.0 when total_jobs is 0."
    ),
    "fields": FIELD_DEFINITIONS,
    "trends": (
        "quality_daily stores one snapshot per UTC day; GET /v1/quality returns the "
        "latest snapshot plus up to history_limit recent snapshots."
    ),
    "notes": [
        "Fill rates are computed from the same predicates listed under fields.",
        "Snapshots are local observations, not statistically weighted estimates.",
        "No external LinkedIn or LinkFetch coverage claims are derived from these rates.",
    ],
}


def compute_quality(conn: Any, now: str | None = None) -> dict[str, Any]:
    now = now or now_iso()
    day = now[:10]
    total = conn.execute("SELECT COUNT(*) FROM jobs").fetchone()[0] or 0
    fill: dict[str, float] = {}
    for field in QUALITY_FIELDS:
        if field in ("job_functions", "skills"):
            cond = f"{field} IS NOT NULL AND {field} != '' AND {field} != '[]'"
        elif field == "salary_min":
            cond = "salary_min IS NOT NULL"
        else:
            cond = f"{field} IS NOT NULL AND {field} != ''"
        count = conn.execute(f"SELECT COUNT(*) FROM jobs WHERE {cond}").fetchone()[0]
        fill[field] = round(100.0 * count / total, 1) if total else 0.0
    new_jobs = conn.execute(
        "SELECT COUNT(*) FROM jobs WHERE substr(first_seen_at, 1, 10) = ?", (day,)
    ).fetchone()[0]
    closed_jobs = conn.execute(
        "SELECT COUNT(*) FROM jobs WHERE closed_at IS NOT NULL AND substr(closed_at, 1, 10) = ?",
        (day,),
    ).fetchone()[0]
    return {
        "day": day,
        "sample_size": total,
        "total_jobs": total,
        "new_jobs": new_jobs,
        "closed_jobs": closed_jobs,
        "fill": fill,
    }


def upsert_quality(conn: Any, snapshot: dict[str, Any], now: str | None = None) -> None:
    conn.execute(
        "INSERT INTO quality_daily (day, total_jobs, new_jobs, closed_jobs, fill_json, updated_at) "
        "VALUES (?, ?, ?, ?, ?, ?) "
        "ON CONFLICT(day) DO UPDATE SET total_jobs = excluded.total_jobs, new_jobs = excluded.new_jobs, "
        "closed_jobs = excluded.closed_jobs, fill_json = excluded.fill_json, updated_at = excluded.updated_at",
        (
            snapshot["day"],
            snapshot["total_jobs"],
            snapshot["new_jobs"],
            snapshot["closed_jobs"],
            json.dumps(snapshot["fill"]),
            now or now_iso(),
        ),
    )


def snapshot_quality(conn: Any, now: str | None = None) -> dict[str, Any]:
    now = now or now_iso()
    snapshot = compute_quality(conn, now)
    upsert_quality(conn, snapshot, now)
    return snapshot


def get_quality(history_limit: int = 30) -> dict[str, Any]:
    with db() as conn:
        rows = conn.execute(
            "SELECT day, total_jobs, new_jobs, closed_jobs, fill_json, updated_at "
            "FROM quality_daily ORDER BY day DESC LIMIT ?",
            (history_limit,),
        ).fetchall()
    history = []
    for row in rows:
        try:
            fill = json.loads(row["fill_json"] or "{}")
        except ValueError:
            fill = {}
        history.append(
            {
                "day": row["day"],
                "sample_size": row["total_jobs"],
                "total_jobs": row["total_jobs"],
                "new_jobs": row["new_jobs"],
                "closed_jobs": row["closed_jobs"],
                "fill": fill,
                "updated_at": row["updated_at"],
            }
        )
    return {
        "latest": history[0] if history else None,
        "history": history,
        "sample_size": history[0]["total_jobs"] if history else 0,
        "methodology": METHODOLOGY,
    }
