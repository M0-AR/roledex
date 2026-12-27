import csv
import hashlib
import json
import re
from datetime import date, datetime, time, timedelta, timezone
from pathlib import Path
from typing import Any

import duckdb

from app.config import settings
from app.db import db, now_iso
from app.service.canonical import (
    CANONICAL_COLUMNS,
    CANONICAL_NAMES,
    canonical_job,
    csv_value,
)
from app.service.errors import ServiceError
from app.service.provenance import (
    PROVENANCE_COLUMNS,
    PROVENANCE_NAMES,
    export_fields,
    provenance_for_job_row,
    provenance_map,
)

DAY_RE = re.compile(r"^\d{4}-\d{2}-\d{2}$")
FORMATS = {"parquet", "jsonl", "csv"}
MEDIA_TYPES = {
    "parquet": "application/vnd.apache.parquet",
    "csv": "text/csv",
    "jsonl": "application/x-ndjson",
    "json": "application/json",
}


def _validate_day(day: str | None) -> str:
    resolved = day or now_iso()[:10]
    if not DAY_RE.match(resolved):
        raise ServiceError("validation_error", "day must be YYYY-MM-DD", 422)
    try:
        date.fromisoformat(resolved)
    except ValueError as exc:
        raise ServiceError("validation_error", "day must be a valid date", 422) from exc
    return resolved


def _sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as fh:
        for chunk in iter(lambda: fh.read(1 << 20), b""):
            digest.update(chunk)
    return digest.hexdigest()


def _write_jsonl(rows: list[dict[str, Any]], path: Path, columns: list[str] | None = None) -> None:
    names = columns or CANONICAL_NAMES
    with path.open("w", encoding="utf-8") as fh:
        for row in rows:
            fh.write(json.dumps({name: row.get(name) for name in names}, ensure_ascii=False) + "\n")


def _write_csv(rows: list[dict[str, Any]], columns: list[str], path: Path) -> None:
    with path.open("w", encoding="utf-8", newline="") as fh:
        writer = csv.writer(fh)
        writer.writerow(columns)
        for row in rows:
            writer.writerow([csv_value(row.get(name)) for name in columns])


def _write_parquet(rows: list[dict[str, Any]], columns: list[tuple[str, str]], parquet_path: Path) -> None:
    con = duckdb.connect()
    try:
        if parquet_path.exists():
            parquet_path.unlink()
        ddl = ", ".join(f'"{name}" {sql_type}' for name, sql_type in columns)
        con.execute(f"CREATE TABLE jobs_schema ({ddl})")
        if rows:
            placeholders = ", ".join(["?"] * len(columns))
            names = [name for name, _ in columns]
            con.executemany(
                f"INSERT INTO jobs_schema VALUES ({placeholders})",
                [tuple(row.get(name) for name in names) for row in rows],
            )
        target = str(parquet_path).replace("'", "''")
        con.execute(f"COPY jobs_schema TO '{target}' (FORMAT PARQUET)")
    finally:
        con.close()


def _canonical_rows(
    conn: Any, raw_rows: list[dict[str, Any]], include_provenance: bool
) -> list[dict[str, Any]]:
    rows = [canonical_job(row) for row in raw_rows]
    if not include_provenance:
        return rows
    stored = provenance_map(conn, [row.get("job_id") for row in raw_rows])
    for raw, item in zip(raw_rows, rows):
        job_id = raw.get("job_id")
        prov = stored.get(int(job_id)) if job_id is not None else None
        if prov is None:
            prov = provenance_for_job_row(raw)
        item.update(export_fields(prov))
    return rows


def _cohort_rows(day: str, include_provenance: bool = False) -> list[dict[str, Any]]:
    with db() as conn:
        rows = [
            dict(row)
            for row in conn.execute(
                "SELECT * FROM jobs WHERE substr(first_seen_at, 1, 10) = ? ORDER BY job_id",
                (day,),
            ).fetchall()
        ]
        return _canonical_rows(conn, rows, include_provenance)


def _finalize_at(day: str) -> str:
    day_date = date.fromisoformat(day)
    delay = settings.dataset_finalize_delay_days
    moment = datetime.combine(day_date + timedelta(days=delay + 1), time.min, tzinfo=timezone.utc)
    return moment.isoformat(timespec="seconds").replace("+00:00", "Z")


def _is_finalized(day: str, at: str | None = None) -> bool:
    stamp = at or now_iso()
    try:
        current = datetime.fromisoformat(stamp.replace("Z", "+00:00"))
    except ValueError:
        current = datetime.now(timezone.utc)
    target = datetime.fromisoformat(_finalize_at(day).replace("Z", "+00:00"))
    return current >= target


def build_daily_export(
    day: str | None = None,
    stamp: str | None = None,
    include_provenance: bool = False,
) -> dict[str, Any]:
    day = _validate_day(day)
    target_dir = settings.days_dir / f"day={day}"
    target_dir.mkdir(parents=True, exist_ok=True)
    rows = _cohort_rows(day, include_provenance=include_provenance)
    columns = CANONICAL_COLUMNS + (PROVENANCE_COLUMNS if include_provenance else [])
    names = CANONICAL_NAMES + (PROVENANCE_NAMES if include_provenance else [])
    parquet_path = target_dir / "jobs.parquet"
    csv_path = target_dir / "jobs.csv"
    jsonl_path = target_dir / "jobs.jsonl"
    _write_parquet(rows, columns, parquet_path)
    _write_csv(rows, names, csv_path)
    _write_jsonl(rows, jsonl_path, names)
    finalized_at = _finalize_at(day)
    manifest = {
        "day": day,
        "generated_at": now_iso(),
        "rows": len(rows),
        "columns": names,
        "includes_provenance": bool(include_provenance),
        "finalized": _is_finalized(day, stamp),
        "finalize_at": finalized_at,
        "files": {
            "jobs.parquet": {"sha256": _sha256(parquet_path), "bytes": parquet_path.stat().st_size},
            "jobs.csv": {"sha256": _sha256(csv_path), "bytes": csv_path.stat().st_size},
            "jobs.jsonl": {"sha256": _sha256(jsonl_path), "bytes": jsonl_path.stat().st_size},
        },
    }
    (target_dir / "manifest.json").write_text(json.dumps(manifest, indent=2), encoding="utf-8")
    if manifest["finalized"]:
        from app.service import webhooks

        webhooks.enqueue_event(
            "dataset.finalized", manifest, key=f"dataset_finalized:{day}"
        )
    return manifest


def export_slice(
    fmt: str = "parquet",
    day: str | None = None,
    include_provenance: bool = False,
) -> dict[str, Any]:
    fmt = (fmt or "parquet").lower()
    if fmt not in FORMATS:
        raise ServiceError("validation_error", f"format must be one of {sorted(FORMATS)}", 422)
    day = _validate_day(day)
    manifest = build_daily_export(day, include_provenance=include_provenance)
    path = settings.days_dir / f"day={day}" / f"jobs.{fmt}"
    return {
        "format": fmt,
        "day": day,
        "path": str(path),
        "filename": f"jobs-{day}.{fmt}",
        "media_type": MEDIA_TYPES[fmt],
        "rows": manifest["rows"],
        "columns": manifest["columns"],
        "sha256": manifest["files"][f"jobs.{fmt}"]["sha256"],
    }


def _filtered_rows(
    country: str | None = None,
    industry: str | None = None,
    role: str | None = None,
    company: str | None = None,
    date_from: str | None = None,
    date_to: str | None = None,
    day: str | None = None,
    include_provenance: bool = False,
) -> list[dict[str, Any]]:
    clauses: list[str] = []
    params: list[Any] = []
    if day:
        day = _validate_day(day)
        clauses.append("substr(first_seen_at, 1, 10) = ?")
        params.append(day)
    if country:
        clauses.append("upper(country_code) = upper(?)")
        params.append(country.strip())
    if industry:
        clauses.append("(lower(COALESCE(industries, '')) LIKE ? OR lower(COALESCE(job_functions, '')) LIKE ?)")
        needle = f"%{industry.strip().lower()}%"
        params.extend([needle, needle])
    if role:
        clauses.append("(lower(COALESCE(title, '')) LIKE ? OR lower(COALESCE(job_functions, '')) LIKE ?)")
        needle = f"%{role.strip().lower()}%"
        params.extend([needle, needle])
    if company:
        clauses.append("(lower(COALESCE(company_name, '')) LIKE ? OR lower(COALESCE(company_slug, '')) LIKE ?)")
        needle = f"%{company.strip().lower()}%"
        params.extend([needle, needle])
    if date_from:
        date_from = _validate_day(date_from)
        clauses.append("substr(first_seen_at, 1, 10) >= ?")
        params.append(date_from)
    if date_to:
        date_to = _validate_day(date_to)
        clauses.append("substr(first_seen_at, 1, 10) <= ?")
        params.append(date_to)
    where = (" WHERE " + " AND ".join(clauses)) if clauses else ""
    with db() as conn:
        rows = [
            dict(row)
            for row in conn.execute(f"SELECT * FROM jobs{where} ORDER BY job_id", params).fetchall()
        ]
        return _canonical_rows(conn, rows, include_provenance)


def build_slice(
    fmt: str = "parquet",
    country: str | None = None,
    industry: str | None = None,
    role: str | None = None,
    company: str | None = None,
    date_from: str | None = None,
    date_to: str | None = None,
    day: str | None = None,
    include_provenance: bool = False,
) -> dict[str, Any]:
    fmt = (fmt or "parquet").lower()
    if fmt not in {"parquet", "csv", "jsonl"}:
        raise ServiceError("validation_error", "format must be parquet, csv or jsonl", 422)
    if date_from and date_to and date_from > date_to:
        raise ServiceError("validation_error", "date_from must be before date_to", 422)
    rows = _filtered_rows(
        country=country, industry=industry, role=role, company=company,
        date_from=date_from, date_to=date_to, day=day,
        include_provenance=include_provenance,
    )
    columns = CANONICAL_NAMES + (PROVENANCE_NAMES if include_provenance else [])
    column_schema = CANONICAL_COLUMNS + (PROVENANCE_COLUMNS if include_provenance else [])
    key = json.dumps(
        [country, industry, role, company, date_from, date_to, day, bool(include_provenance)],
        sort_keys=True, ensure_ascii=False,
    )
    digest = hashlib.sha256(key.encode("utf-8")).hexdigest()[:12]
    settings.exports_dir.mkdir(parents=True, exist_ok=True)
    path = settings.exports_dir / f"linkedin-jobs-slice-{digest}.{fmt}"
    if fmt == "parquet":
        _write_parquet(rows, column_schema, path)
    elif fmt == "csv":
        _write_csv(rows, columns, path)
    else:
        _write_jsonl(rows, path, columns)
    return {
        "format": fmt,
        "path": str(path),
        "filename": path.name,
        "media_type": MEDIA_TYPES[fmt],
        "rows": len(rows),
        "columns": columns,
        "bytes": path.stat().st_size,
        "sha256": _sha256(path),
        "filters": {
            "country": country, "industry": industry, "role": role,
            "company": company, "date_from": date_from, "date_to": date_to, "day": day,
        },
    }


def _pct(filled: int, total: int) -> str:
    if not total:
        return "0.0%"
    return f"{(filled / total) * 100:.1f}%"


def _is_filled(value: Any) -> bool:
    if value is None:
        return False
    if isinstance(value, str):
        return bool(value.strip())
    if isinstance(value, (list, tuple, dict)):
        return len(value) > 0
    if isinstance(value, bool):
        return True
    return True


def dataset_full_info(conn: Any) -> dict[str, Any]:
    totals = conn.execute(
        "SELECT COUNT(*) AS total, "
        "SUM(CASE WHEN closed_at IS NULL THEN 1 ELSE 0 END) AS active, "
        "SUM(CASE WHEN salary_min IS NOT NULL OR salary_max IS NOT NULL OR salary_raw IS NOT NULL THEN 1 ELSE 0 END) AS with_salary, "
        "SUM(CASE WHEN applicant_count IS NOT NULL THEN 1 ELSE 0 END) AS with_applicants, "
        "MIN(substr(first_seen_at, 1, 10)) AS coverage_start, "
        "MAX(substr(first_seen_at, 1, 10)) AS coverage_end "
        "FROM jobs"
    ).fetchone()
    companies = conn.execute("SELECT COUNT(*) FROM companies").fetchone()[0]
    return {
        "total_jobs": totals["total"] or 0,
        "total_companies": companies,
        "active_jobs": totals["active"] or 0,
        "jobs_with_parsed_salary": totals["with_salary"] or 0,
        "jobs_with_applicant_count": totals["with_applicants"] or 0,
        "coverage_start": totals["coverage_start"],
        "coverage_end": totals["coverage_end"],
    }


def sample_payload(limit: int | None = None) -> dict[str, Any]:
    size = limit or settings.sample_size
    size = max(1, min(int(size), 10_000))
    with db() as conn:
        full = dataset_full_info(conn)
        raw_rows = [
            dict(row)
            for row in conn.execute(
                "SELECT * FROM jobs ORDER BY job_id LIMIT ?", (size,)
            ).fetchall()
        ]
    jobs = [canonical_job(row) for row in raw_rows]
    coverage = {}
    for name in CANONICAL_NAMES:
        if name in {"job_id", "first_seen_at", "last_seen_at", "source", "posted_at_precision"}:
            continue
        filled = sum(1 for row in jobs if _is_filled(row.get(name)))
        coverage[name] = _pct(filled, len(jobs))
    return {
        "dataset": "Roledex LinkedIn Jobs",
        "schema": "v2 (data.jobs)",
        "sample_size": len(jobs),
        "sampled_at": now_iso(),
        "source": "local archive",
        "about": (
            "A sample of public LinkedIn job postings collected by this Roledex instance, "
            "in the same 30 columns as the dataset files."
        ),
        "full_dataset": full,
        "sample_field_coverage": coverage,
        "notes": [
            "Columns follow the LinkFetch canonical 30-column dataset schema (data.jobs).",
            "Contact emails, phone numbers and personal profile URLs in descriptions are replaced with "
            "[redacted-email], [redacted-phone] and [redacted-profile-url].",
            "Not affiliated with, endorsed by, or sponsored by LinkedIn or LinkFetch.",
        ],
        "jobs": jobs,
    }


def dataset_summary() -> dict[str, Any]:
    with db() as conn:
        full = dataset_full_info(conn)
        raw_rows = [dict(row) for row in conn.execute("SELECT * FROM jobs").fetchall()]
    rows = [canonical_job(row) for row in raw_rows]
    columns = []
    for name, sql_type in CANONICAL_COLUMNS:
        filled = sum(1 for row in rows if _is_filled(row.get(name)))
        columns.append({"name": name, "type": sql_type, "fill": _pct(filled, len(rows))})
    exports = list_days()
    return {
        "name": "Roledex LinkedIn Jobs",
        "schema": "v2 (data.jobs)",
        "columns": columns,
        "column_count": len(columns),
        **full,
        "exports": exports,
    }


def list_days() -> list[dict[str, Any]]:
    base = settings.days_dir
    if not base.exists():
        return []
    out = []
    for manifest_path in sorted(base.glob("day=*/manifest.json")):
        try:
            manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
        except (ValueError, OSError):
            continue
        out.append({
            "day": manifest.get("day"),
            "rows": manifest.get("rows"),
            "finalized": bool(manifest.get("finalized")),
            "finalize_at": manifest.get("finalize_at"),
            "generated_at": manifest.get("generated_at"),
            "files": sorted((manifest.get("files") or {}).keys()),
        })
    return out


def _read_manifest(day: str) -> dict[str, Any] | None:
    path = settings.days_dir / f"day={day}" / "manifest.json"
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None


def finalize_due_exports(stamp: str | None = None) -> list[dict[str, Any]]:
    from app.service import webhooks

    stamp = stamp or now_iso()
    finalized: list[dict[str, Any]] = []
    for item in list_days():
        day = item.get("day")
        if not day:
            continue
        if item.get("finalized"):
            key = f"dataset_finalized:{day}"
            with db() as conn:
                exists = conn.execute(
                    "SELECT 1 FROM webhook_outbox WHERE outbox_key = ?", (key,)
                ).fetchone()
            if exists is None:
                manifest = _read_manifest(day)
                if manifest is not None:
                    webhooks.enqueue_event("dataset.finalized", manifest, key=key)
            continue
        if _is_finalized(day, stamp):
            previous = _read_manifest(day) or {}
            manifest = build_daily_export(
                day,
                stamp=stamp,
                include_provenance=bool(previous.get("includes_provenance")),
            )
            finalized.append(manifest)
    return finalized
