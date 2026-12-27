from typing import Any

from app.collector.detail import DETAIL_URL
from app.collector.search import SEARCH_URL
from app.db import db, now_iso

SOURCE_SEARCH = "search"
SOURCE_RECOVERY = "recovery"
EXTRACTION_CARD = "card_html"
EXTRACTION_JSONLD = "jsonld"
EXTRACTION_HTML = "html"
DETAIL_SOURCE_DETAIL = "detail"
DETAIL_SOURCE_VIEW = "view_fallback"

PROVENANCE_COLUMNS: list[tuple[str, str]] = [
    ("source_kind", "VARCHAR"),
    ("source_endpoint", "VARCHAR"),
    ("extraction_method", "VARCHAR"),
    ("confidence", "DOUBLE"),
    ("first_observed_at", "VARCHAR"),
    ("last_observed_at", "VARCHAR"),
    ("detail_source", "VARCHAR"),
    ("detail_endpoint", "VARCHAR"),
    ("detail_extraction_method", "VARCHAR"),
    ("detail_confidence", "DOUBLE"),
    ("detail_observed_at", "VARCHAR"),
]
PROVENANCE_NAMES = [name for name, _ in PROVENANCE_COLUMNS]


def _confidence_label(value: Any) -> str | None:
    if value is None:
        return None
    score = float(value)
    if score >= 0.85:
        return "high"
    if score >= 0.65:
        return "medium"
    return "low"


def _confidence_for(detail_source: str | None, detail_method: str | None) -> float:
    if not detail_source:
        return 0.5
    method = (detail_method or "").lower()
    if detail_source == DETAIL_SOURCE_VIEW:
        return 0.75
    if "jsonld" in method:
        return 0.95
    if "html" in method:
        return 0.8
    return 0.7


def provenance_from_row(row: Any) -> dict[str, Any] | None:
    if row is None:
        return None
    item = dict(row)
    item.setdefault("detail_observed_at", None)
    if item.get("confidence") is not None:
        item["confidence"] = float(item["confidence"])
    item["confidence_label"] = _confidence_label(item.get("confidence"))
    item["detail_confidence"] = item["confidence"] if item.get("detail_source") else None
    return item


def provenance_for_job_row(row: Any) -> dict[str, Any]:
    d = dict(row)
    raw_source = (d.get("source") or "search").strip().lower()
    if raw_source in {"id", "by_id", "recovered", "detail"}:
        source_kind = SOURCE_RECOVERY
    else:
        source_kind = SOURCE_SEARCH
    detail_status = (d.get("detail_status") or "").strip().lower()
    has_detail = bool(d.get("detail_fetched_at")) or detail_status in {"full", "partial"}
    job_id = d.get("job_id")
    detail_endpoint = None
    source_endpoint = SEARCH_URL
    if job_id is not None:
        try:
            detail_endpoint = DETAIL_URL.format(job_id=int(job_id))
        except (TypeError, ValueError):
            detail_endpoint = None
        if source_kind == SOURCE_RECOVERY and detail_endpoint:
            source_endpoint = detail_endpoint
    if not has_detail:
        detail_endpoint = None
    detail_method = EXTRACTION_HTML if has_detail else None
    detail_source = DETAIL_SOURCE_DETAIL if has_detail else None
    confidence = _confidence_for(detail_source, detail_method)
    first = d.get("first_seen_at") or d.get("last_seen_at")
    last = d.get("last_seen_at") or first
    return provenance_from_row(
        {
            "job_id": int(job_id) if job_id is not None else None,
            "source_kind": source_kind,
            "source_endpoint": source_endpoint,
            "extraction_method": EXTRACTION_HTML if has_detail else EXTRACTION_CARD,
            "detail_source": detail_source,
            "detail_endpoint": detail_endpoint,
            "detail_extraction_method": detail_method,
            "confidence": confidence,
            "first_observed_at": first,
            "last_observed_at": last,
            "detail_observed_at": d.get("detail_fetched_at") if has_detail else None,
            "updated_at": last,
            "derived": True,
        }
    ) or {}


def get_provenance(job_id: int, conn: Any | None = None) -> dict[str, Any] | None:
    def load(connection: Any) -> dict[str, Any] | None:
        row = connection.execute(
            "SELECT * FROM job_provenance WHERE job_id = ?", (int(job_id),)
        ).fetchone()
        return provenance_from_row(row)

    if conn is not None:
        return load(conn)
    with db() as connection:
        return load(connection)


def provenance_map(conn: Any, job_ids: list[int]) -> dict[int, dict[str, Any]]:
    ids = sorted({int(value) for value in job_ids})
    if not ids:
        return {}
    out: dict[int, dict[str, Any]] = {}
    for start in range(0, len(ids), 500):
        chunk = ids[start : start + 500]
        marks = ", ".join("?" for _ in chunk)
        rows = conn.execute(
            f"SELECT * FROM job_provenance WHERE job_id IN ({marks})", chunk
        ).fetchall()
        for row in rows:
            out[int(row["job_id"])] = provenance_from_row(row) or {}
    return out


def export_fields(prov: dict[str, Any] | None) -> dict[str, Any]:
    item = prov or {}
    return {name: item.get(name) for name in PROVENANCE_NAMES}


def record_observation(
    conn: Any,
    job_id: int,
    *,
    source_endpoint: str | None = None,
    source_kind: str | None = None,
    extraction_method: str | None = None,
    detail_source: str | None = None,
    detail_endpoint: str | None = None,
    detail_extraction_method: str | None = None,
    observed_at: str | None = None,
    overwrite_source: bool = False,
    confidence: float | None = None,
) -> dict[str, Any]:
    stamp = observed_at or now_iso()
    row = conn.execute(
        "SELECT * FROM job_provenance WHERE job_id = ?", (int(job_id),)
    ).fetchone()
    existing = dict(row) if row else None
    if existing:
        first = existing.get("first_observed_at") or stamp
        if overwrite_source or not existing.get("source_endpoint"):
            final_source_endpoint = source_endpoint if source_endpoint is not None else existing.get("source_endpoint")
            final_source_kind = source_kind if source_kind is not None else existing.get("source_kind")
            final_extraction = extraction_method if extraction_method is not None else existing.get("extraction_method")
        else:
            final_source_endpoint = existing.get("source_endpoint")
            final_source_kind = existing.get("source_kind")
            final_extraction = existing.get("extraction_method")
        if detail_source is not None:
            final_detail_source = detail_source
            final_detail_endpoint = detail_endpoint
            final_detail_method = detail_extraction_method
            final_detail_observed = stamp
            final_confidence = (
                float(confidence)
                if confidence is not None
                else _confidence_for(final_detail_source, final_detail_method)
            )
        else:
            final_detail_source = existing.get("detail_source")
            final_detail_endpoint = existing.get("detail_endpoint")
            final_detail_method = existing.get("detail_extraction_method")
            final_detail_observed = existing.get("detail_observed_at")
            final_confidence = (
                float(confidence)
                if confidence is not None
                else (
                    float(existing["confidence"])
                    if existing.get("confidence") is not None
                    else _confidence_for(final_detail_source, final_detail_method)
                )
            )
    else:
        first = stamp
        final_source_endpoint = source_endpoint or DETAIL_URL
        final_source_kind = source_kind or SOURCE_SEARCH
        final_extraction = extraction_method or EXTRACTION_HTML
        final_detail_source = detail_source
        final_detail_endpoint = detail_endpoint if detail_source is not None else None
        final_detail_method = detail_extraction_method if detail_source is not None else None
        final_detail_observed = stamp if detail_source is not None else None
        final_confidence = (
            float(confidence)
            if confidence is not None
            else _confidence_for(final_detail_source, final_detail_method)
        )
    conn.execute(
        "INSERT INTO job_provenance "
        "(job_id, source_endpoint, source_kind, extraction_method, detail_source, "
        "detail_endpoint, detail_extraction_method, confidence, first_observed_at, "
        "last_observed_at, detail_observed_at, updated_at) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?) "
        "ON CONFLICT(job_id) DO UPDATE SET "
        "source_endpoint = excluded.source_endpoint, source_kind = excluded.source_kind, "
        "extraction_method = excluded.extraction_method, detail_source = excluded.detail_source, "
        "detail_endpoint = excluded.detail_endpoint, "
        "detail_extraction_method = excluded.detail_extraction_method, "
        "confidence = excluded.confidence, first_observed_at = excluded.first_observed_at, "
        "last_observed_at = excluded.last_observed_at, "
        "detail_observed_at = excluded.detail_observed_at, updated_at = excluded.updated_at",
        (
            int(job_id),
            final_source_endpoint,
            final_source_kind,
            final_extraction,
            final_detail_source,
            final_detail_endpoint,
            final_detail_method,
            final_confidence,
            first,
            stamp,
            final_detail_observed,
            stamp,
        ),
    )
    return get_provenance(job_id, conn) or {}


def record_card_observed(conn: Any, job_id: int, observed_at: str | None = None) -> dict[str, Any]:
    return record_observation(
        conn,
        job_id,
        source_endpoint=SEARCH_URL,
        source_kind=SOURCE_SEARCH,
        extraction_method=EXTRACTION_CARD,
        observed_at=observed_at,
    )


def detail_metadata(parsed: dict[str, Any], *, recovery: bool = False) -> dict[str, Any]:
    meta = parsed.get("_provenance") if isinstance(parsed.get("_provenance"), dict) else {}
    detail_source = meta.get("detail_source") or DETAIL_SOURCE_DETAIL
    detail_endpoint = meta.get("detail_endpoint") or DETAIL_URL
    method = meta.get("detail_extraction_method") or meta.get("extraction_method") or EXTRACTION_HTML
    source_kind = meta.get("source_kind") or (SOURCE_RECOVERY if recovery else "detail")
    return {
        "source_endpoint": meta.get("source_endpoint") or detail_endpoint,
        "source_kind": source_kind,
        "extraction_method": meta.get("extraction_method") or method,
        "detail_source": detail_source,
        "detail_endpoint": detail_endpoint,
        "detail_extraction_method": method,
        "confidence": meta.get("confidence"),
    }


def record_detail_observed(
    conn: Any,
    job_id: int,
    parsed: dict[str, Any],
    observed_at: str | None = None,
    *,
    recovery: bool = False,
) -> dict[str, Any]:
    meta = detail_metadata(parsed, recovery=recovery)
    return record_observation(
        conn,
        int(job_id),
        source_endpoint=meta["source_endpoint"] if recovery else None,
        source_kind=meta["source_kind"] if recovery else None,
        extraction_method=meta["extraction_method"] if recovery else None,
        detail_source=meta["detail_source"],
        detail_endpoint=meta["detail_endpoint"],
        detail_extraction_method=meta["detail_extraction_method"],
        observed_at=observed_at,
        overwrite_source=recovery,
        confidence=meta.get("confidence"),
    )


def touch_observed(conn: Any, job_id: int, observed_at: str | None = None) -> None:
    stamp = observed_at or now_iso()
    conn.execute(
        "UPDATE job_provenance SET last_observed_at = ?, updated_at = ? WHERE job_id = ?",
        (stamp, stamp, int(job_id)),
    )
