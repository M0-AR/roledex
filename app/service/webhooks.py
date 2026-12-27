import hashlib
import hmac
import json
import logging
import secrets
import socket
import time
from datetime import datetime, timedelta, timezone
from typing import Any
from urllib.parse import urlparse

import httpx

from app.config import settings
from app.db import db, now_iso
from app.service.errors import NotFoundError, ServiceError

log = logging.getLogger("roledex.webhooks")

ALLOWED_EVENTS = {
    "job.created",
    "job.updated",
    "job.closed",
    "job.reopened",
    "job.recovered",
    "watchlist.run.completed",
    "dataset.finalized",
    "webhook.test",
}
RETRYABLE_STATUS = {408, 425, 429, 500, 502, 503, 504}


def _clean_events(events: Any) -> list[str]:
    if events is None:
        return ["*"]
    if isinstance(events, str):
        raw = events.split(",")
    elif isinstance(events, (list, tuple, set)):
        raw = [str(item) for item in events]
    else:
        raise ServiceError("validation_error", "events must be a string or list", 422)
    clean = sorted({item.strip() for item in raw if item and item.strip()})
    if not clean:
        raise ServiceError("validation_error", "at least one event is required", 422)
    if "*" in clean:
        return ["*"]
    invalid = [item for item in clean if item not in ALLOWED_EVENTS]
    if invalid:
        raise ServiceError(
            "validation_error",
            f"unsupported events: {', '.join(invalid)}; allowed: {', '.join(sorted(ALLOWED_EVENTS))}",
            422,
        )
    return clean


def _validate_url(url: str | None) -> str:
    clean = (url or "").strip()
    if not clean:
        raise ServiceError("validation_error", "url is required", 422)
    if len(clean) > 2048:
        raise ServiceError("validation_error", "url is too long", 422)
    parsed = urlparse(clean)
    if parsed.scheme not in {"http", "https"} or not parsed.netloc:
        raise ServiceError("validation_error", "url must be an absolute http or https URL", 422)
    return clean


def _iso_after(seconds: int | float) -> str:
    moment = datetime.now(timezone.utc) + timedelta(seconds=float(seconds))
    return moment.isoformat(timespec="seconds").replace("+00:00", "Z")


def _endpoint_from_row(
    row: Any,
    include_secret: bool = False,
    include_previous_secret: bool = False,
) -> dict[str, Any]:
    item = dict(row)
    secret = item.get("secret") or ""
    previous = item.get("previous_secret")
    expires = item.get("previous_secret_expires_at")
    previous_active = bool(previous and expires and str(expires) > now_iso())
    previous_version = item.get("previous_secret_version")
    item["events"] = [value for value in (item.get("events") or "*").split(",") if value]
    item["active"] = bool(item.get("active"))
    item["secret_suffix"] = secret[-4:] if secret else None
    item["secret_version"] = int(item.get("secret_version") or 1)
    item["previous_secret_suffix"] = previous[-4:] if previous_active else None
    item["previous_secret_version"] = (
        int(previous_version) if previous_active and previous_version is not None else None
    )
    item["previous_secret_active"] = previous_active
    item["previous_secret_expires_at"] = expires if previous_active else None
    versions = [item["secret_version"]]
    if previous_active and item["previous_secret_version"] is not None:
        versions.append(item["previous_secret_version"])
    item["signing_versions"] = versions
    item.pop("previous_secret", None)
    if include_previous_secret and previous_active:
        item["previous_secret"] = previous
    if include_secret:
        item["secret"] = secret
    else:
        item.pop("secret", None)
    return item


def create_endpoint(
    url: str,
    events: Any = None,
    description: str | None = None,
    secret: str | None = None,
) -> dict[str, Any]:
    clean_url = _validate_url(url)
    clean_events = _clean_events(events)
    clean_secret = (secret or "").strip() or "whsec_" + secrets.token_hex(24)
    with db() as conn:
        cur = conn.execute(
            "INSERT INTO webhook_endpoints "
            "(url, secret, events, description, active, created_at, secret_version) "
            "VALUES (?, ?, ?, ?, 1, ?, 1)",
            (
                clean_url,
                clean_secret,
                ",".join(clean_events),
                (description or "").strip() or None,
                now_iso(),
            ),
        )
        row = conn.execute(
            "SELECT * FROM webhook_endpoints WHERE id = ?", (cur.lastrowid,)
        ).fetchone()
    return _endpoint_from_row(row, include_secret=True)


def list_endpoints() -> list[dict[str, Any]]:
    with db() as conn:
        rows = conn.execute("SELECT * FROM webhook_endpoints ORDER BY id").fetchall()
    return [_endpoint_from_row(row) for row in rows]


def get_endpoint(endpoint_id: int) -> dict[str, Any]:
    with db() as conn:
        row = conn.execute(
            "SELECT * FROM webhook_endpoints WHERE id = ?", (int(endpoint_id),)
        ).fetchone()
    if row is None:
        raise NotFoundError("webhook_not_found", f"webhook {endpoint_id} not found")
    return _endpoint_from_row(row)


def delete_endpoint(endpoint_id: int) -> None:
    with db() as conn:
        cur = conn.execute("DELETE FROM webhook_endpoints WHERE id = ?", (int(endpoint_id),))
        if cur.rowcount == 0:
            raise NotFoundError("webhook_not_found", f"webhook {endpoint_id} not found")
        conn.execute(
            "DELETE FROM webhook_deliveries WHERE endpoint_id = ?",
            (int(endpoint_id),),
        )


def sign(secret: str, body: bytes, timestamp: int | None = None) -> str:
    return sign_many([secret], body, timestamp=timestamp)


def sign_many(secrets_list: list[str], body: bytes, timestamp: int | None = None) -> str:
    stamp = int(timestamp if timestamp is not None else time.time())
    parts = [f"t={stamp}"]
    message = f"{stamp}.".encode("utf-8") + body
    for secret in secrets_list:
        digest = hmac.new(secret.encode("utf-8"), message, hashlib.sha256).hexdigest()
        parts.append(f"v1={digest}")
    return ",".join(parts)


def _delivery_headers(
    item: dict[str, Any],
    event: str,
    body: bytes,
    event_id: str,
) -> dict[str, str]:
    signing_secrets: list[str] = []
    previous = item.get("previous_secret")
    if previous:
        expires = item.get("previous_secret_expires_at")
        if not expires or str(expires) > now_iso():
            signing_secrets.append(str(previous))
    signing_secrets.append(str(item.get("secret") or ""))
    signature = sign_many(signing_secrets, body)
    version = int(item.get("secret_version") or 1)
    return {
        "Content-Type": "application/json",
        "User-Agent": "Roledex-Webhooks/0.2",
        "X-Roledex-Event": event,
        "X-Roledex-Event-Id": str(event_id),
        "X-Roledex-Delivery": str(event_id),
        "X-Roledex-Idempotency-Key": str(event_id),
        "Idempotency-Key": str(event_id),
        "X-Roledex-Signature": signature,
        "X-Roledex-Signature-Version": str(version),
    }


def _post(url: str, body: bytes, headers: dict[str, str]) -> Any:
    return httpx.post(
        url,
        content=body,
        headers=headers,
        timeout=settings.webhook_timeout_seconds,
    )


def _response_details(response: Any, limit: int) -> tuple[int, int, bool]:
    status_code = int(response.status_code)
    raw = getattr(response, "content", b"") or b""
    if isinstance(raw, str):
        raw = raw.encode("utf-8", errors="replace")
    try:
        size = len(raw)
    except TypeError:
        size = 0
    declared: int | None = None
    headers = getattr(response, "headers", None)
    if headers is not None:
        value = None
        try:
            for key, raw_value in headers.items():
                if str(key).lower() == "content-length":
                    value = raw_value
                    break
        except Exception:
            value = None
        if value is None:
            try:
                value = headers.get("content-length")
            except Exception:
                value = None
        if value is not None and str(value).strip().isdigit():
            declared = int(str(value).strip())
    if declared is not None and declared > size:
        size = declared
    too_large = limit > 0 and (size > limit or (declared is not None and declared > limit))
    return status_code, size, too_large


def _attempt_delivery(
    endpoint: dict[str, Any],
    event: str,
    body: bytes,
    headers: dict[str, str],
    delivery_id: int,
    event_id: str,
    base_attempts: int = 0,
    replayed: bool = False,
) -> dict[str, Any]:
    status_code: int | None = None
    error: str | None = None
    error_type: str | None = None
    error_retryable = False
    response_bytes: int | None = None
    attempts = int(base_attempts or 0)
    max_attempts = max(1, int(settings.webhook_max_attempts))
    limit = max(0, int(settings.webhook_max_response_bytes))
    for attempt in range(1, max_attempts + 1):
        attempts += 1
        status_code = None
        error = None
        error_type = None
        error_retryable = False
        response_bytes = None
        retryable = False
        try:
            response = _post(endpoint["url"], body, headers)
            status_code, response_bytes, too_large = _response_details(response, limit)
            if too_large:
                error_type = "response_too_large"
                error = f"response body exceeds {limit} bytes"
                retryable = False
            elif 200 <= status_code < 300:
                error = None
                error_type = None
                retryable = False
                break
            elif status_code in RETRYABLE_STATUS:
                error_type = "timeout" if status_code == 408 else "retryable_http"
                error = f"HTTP {status_code}"
                retryable = True
            else:
                error_type = "http_error"
                error = f"HTTP {status_code}"
                retryable = False
        except (httpx.TimeoutException, TimeoutError, socket.timeout) as exc:
            status_code = None
            error_type = "timeout"
            error = f"timeout: {exc}" if str(exc) else "timeout"
            error_retryable = True
            retryable = True
        except httpx.RequestError as exc:
            status_code = None
            error_type = "transport_error"
            error = f"{type(exc).__name__}: {exc}"
            error_retryable = True
            retryable = True
        except Exception as exc:
            status_code = None
            error_type = "unexpected_error"
            error = f"{type(exc).__name__}: {exc}"
            error_retryable = True
            retryable = True
        error_retryable = retryable
        if error:
            error = str(error)[:500]
        if not retryable or attempt == max_attempts:
            break
        time.sleep(max(0.0, float(settings.webhook_backoff_seconds)) * attempt)
    delivered = error is None and status_code is not None and 200 <= status_code < 300
    finished = now_iso()
    with db() as conn:
        if replayed:
            conn.execute(
                "UPDATE webhook_deliveries SET status_code = ?, error = ?, error_type = ?, "
                "error_retryable = ?, response_bytes = ?, attempts = ?, delivered_at = ?, "
                "last_attempt_at = ?, replayed_at = ? WHERE id = ?",
                (
                    status_code,
                    error,
                    error_type,
                    1 if error_retryable else 0,
                    response_bytes,
                    attempts,
                    finished if delivered else None,
                    finished,
                    finished,
                    delivery_id,
                ),
            )
        else:
            conn.execute(
                "UPDATE webhook_deliveries SET status_code = ?, error = ?, error_type = ?, "
                "error_retryable = ?, response_bytes = ?, attempts = ?, delivered_at = ?, "
                "last_attempt_at = ? WHERE id = ?",
                (
                    status_code,
                    error,
                    error_type,
                    1 if error_retryable else 0,
                    response_bytes,
                    attempts,
                    finished if delivered else None,
                    finished,
                    delivery_id,
                ),
            )
        if delivered:
            conn.execute(
                "UPDATE webhook_endpoints SET last_success_at = ? WHERE id = ?",
                (finished, int(endpoint["id"])),
            )
        else:
            conn.execute(
                "UPDATE webhook_endpoints SET last_failure_at = ? WHERE id = ?",
                (finished, int(endpoint["id"])),
            )
    return {
        "id": delivery_id,
        "endpoint_id": int(endpoint["id"]),
        "event": event,
        "event_id": event_id,
        "idempotency_key": event_id,
        "attempts": attempts,
        "status_code": status_code,
        "error": error,
        "error_type": error_type,
        "error_retryable": bool(error_retryable),
        "response_bytes": response_bytes,
        "delivered": delivered,
        "delivered_at": finished if delivered else None,
        "replayed": bool(replayed),
    }


def deliver(endpoint: Any, event: str, payload: dict[str, Any]) -> dict[str, Any]:
    item = dict(endpoint)
    event_id = str(payload.get("id") or ("evt_" + secrets.token_hex(12)))
    if "id" not in payload:
        payload = {**payload, "id": event_id}
    body = json.dumps(payload, separators=(",", ":"), ensure_ascii=False).encode("utf-8")
    headers = _delivery_headers(item, event, body, event_id)
    created = now_iso()
    with db() as conn:
        cur = conn.execute(
            "INSERT INTO webhook_deliveries "
            "(endpoint_id, event, payload_json, attempts, created_at, event_id, "
            "idempotency_key, last_attempt_at) VALUES (?, ?, ?, 0, ?, ?, ?, ?)",
            (
                int(item["id"]),
                event,
                body.decode("utf-8"),
                created,
                event_id,
                event_id,
                created,
            ),
        )
        delivery_id = int(cur.lastrowid)
    return _attempt_delivery(
        item, event, body, headers, delivery_id, event_id, base_attempts=0, replayed=False
    )


def _dispatch_payload(event: str, payload: dict[str, Any]) -> list[dict[str, Any]]:
    if not settings.webhooks_enabled:
        return []
    with db() as conn:
        rows = conn.execute(
            "SELECT * FROM webhook_endpoints WHERE active = 1 ORDER BY id"
        ).fetchall()
    endpoints = []
    for row in rows:
        item = _endpoint_from_row(
            row, include_secret=True, include_previous_secret=True
        )
        if "*" in item["events"] or event in item["events"]:
            endpoints.append(item)
    if not endpoints:
        return []
    return [deliver(endpoint, event, payload) for endpoint in endpoints]


def dispatch_event(event: str, data: dict[str, Any]) -> list[dict[str, Any]]:
    if not settings.webhooks_enabled:
        return []
    payload = {
        "id": "evt_" + secrets.token_hex(12),
        "event": event,
        "created_at": now_iso(),
        "data": data,
    }
    return _dispatch_payload(event, payload)


def enqueue_in_conn(
    conn: Any,
    event: str,
    data: dict[str, Any],
    *,
    key: str | None = None,
    event_id: str | None = None,
) -> dict[str, Any]:
    eid = str(event_id) if event_id else "evt_" + secrets.token_hex(12)
    payload = {
        "id": eid,
        "event": event,
        "created_at": now_iso(),
        "data": data,
    }
    outbox_key = key or f"{event}:{eid}"
    payload_json = json.dumps(payload, ensure_ascii=False, separators=(",", ":"))
    conn.execute(
        "INSERT OR IGNORE INTO webhook_outbox "
        "(outbox_key, event_id, event, payload_json, created_at, status, attempts) "
        "VALUES (?, ?, ?, ?, ?, 'pending', 0)",
        (outbox_key, eid, event, payload_json, now_iso()),
    )
    row = conn.execute(
        "SELECT * FROM webhook_outbox WHERE outbox_key = ?", (outbox_key,)
    ).fetchone()
    if row is None:
        row = conn.execute(
            "SELECT * FROM webhook_outbox WHERE event_id = ?", (eid,)
        ).fetchone()
    return dict(row) if row is not None else {}


def enqueue_event(
    event: str,
    data: dict[str, Any],
    *,
    key: str | None = None,
    event_id: str | None = None,
) -> dict[str, Any]:
    with db() as conn:
        return enqueue_in_conn(conn, event, data, key=key, event_id=event_id)


def _claim_outbox(outbox_id: int) -> bool:
    with db() as conn:
        cur = conn.execute(
            "UPDATE webhook_outbox SET status = 'processing', claimed_at = ?, "
            "attempts = attempts + 1 WHERE id = ? AND processed_at IS NULL AND status = 'pending'",
            (now_iso(), int(outbox_id)),
        )
        return cur.rowcount == 1


def drain_outbox(limit: int = 500) -> list[dict[str, Any]]:
    if not settings.webhooks_enabled:
        return []
    limit = max(1, min(int(limit or 500), 5000))
    timeout = max(1, int(settings.webhook_outbox_claim_timeout_seconds or 300))
    cutoff = _iso_after(-timeout)
    with db() as conn:
        conn.execute(
            "UPDATE webhook_outbox SET status = 'pending', claimed_at = NULL "
            "WHERE processed_at IS NULL AND status = 'processing' "
            "AND claimed_at IS NOT NULL AND claimed_at < ?",
            (cutoff,),
        )
        rows = conn.execute(
            "SELECT * FROM webhook_outbox WHERE processed_at IS NULL AND status = 'pending' "
            "ORDER BY id LIMIT ?",
            (limit,),
        ).fetchall()
    deliveries: list[dict[str, Any]] = []
    for row in rows:
        if not _claim_outbox(int(row["id"])):
            continue
        try:
            payload = json.loads(row["payload_json"])
            results = _dispatch_payload(row["event"], payload)
            failed = [item for item in results if not item.get("delivered")]
            error_text = None
            if failed:
                error_text = "; ".join(
                    f"delivery {item.get('id')}: {item.get('error_type') or item.get('error')}"
                    for item in failed
                )[:1000]
            with db() as conn:
                conn.execute(
                    "UPDATE webhook_outbox SET processed_at = ?, status = ?, last_error = ?, "
                    "claimed_at = NULL WHERE id = ?",
                    (
                        now_iso(),
                        "failed" if failed else "done",
                        error_text,
                        row["id"],
                    ),
                )
            deliveries.extend(results)
        except Exception as exc:
            log.exception("webhook outbox dispatch error for event_id=%s", row["event_id"])
            with db() as conn:
                conn.execute(
                    "UPDATE webhook_outbox SET status = 'pending', claimed_at = NULL, "
                    "last_error = ? WHERE id = ?",
                    (f"{type(exc).__name__}: {str(exc)[:500]}", row["id"]),
                )
    return deliveries


def test_endpoint(endpoint_id: int) -> dict[str, Any]:
    with db() as conn:
        row = conn.execute(
            "SELECT * FROM webhook_endpoints WHERE id = ?", (int(endpoint_id),)
        ).fetchone()
    if row is None:
        raise NotFoundError("webhook_not_found", f"webhook {endpoint_id} not found")
    endpoint = _endpoint_from_row(
        row, include_secret=True, include_previous_secret=True
    )
    payload = {
        "id": "evt_" + secrets.token_hex(12),
        "event": "webhook.test",
        "created_at": now_iso(),
        "data": {"message": "Roledex webhook test", "endpoint_id": int(endpoint_id)},
    }
    return deliver(endpoint, "webhook.test", payload)


def rotate_secret(
    endpoint_id: int,
    secret: str | None = None,
    overlap_seconds: int | None = None,
) -> dict[str, Any]:
    with db() as conn:
        row = conn.execute(
            "SELECT * FROM webhook_endpoints WHERE id = ?", (int(endpoint_id),)
        ).fetchone()
        if row is None:
            raise NotFoundError("webhook_not_found", f"webhook {endpoint_id} not found")
        old = dict(row)
        clean_secret = (secret or "").strip() or "whsec_" + secrets.token_hex(24)
        overlap = (
            settings.webhook_secret_overlap_seconds
            if overlap_seconds is None
            else int(overlap_seconds)
        )
        overlap = max(0, int(overlap))
        old_version = int(old.get("secret_version") or 1)
        new_version = old_version + 1
        if overlap > 0:
            previous_secret = old.get("secret") or ""
            previous_version: int | None = old_version
            previous_expires: str | None = _iso_after(overlap)
        else:
            previous_secret = None
            previous_version = None
            previous_expires = None
        conn.execute(
            "UPDATE webhook_endpoints SET secret = ?, secret_version = ?, previous_secret = ?, "
            "previous_secret_version = ?, previous_secret_expires_at = ? WHERE id = ?",
            (
                clean_secret,
                new_version,
                previous_secret,
                previous_version,
                previous_expires,
                int(endpoint_id),
            ),
        )
        updated = conn.execute(
            "SELECT * FROM webhook_endpoints WHERE id = ?", (int(endpoint_id),)
        ).fetchone()
    item = _endpoint_from_row(updated, include_secret=True)
    item["rotated_at"] = now_iso()
    return item


def replay_delivery(endpoint_id: int, delivery_id: int) -> dict[str, Any]:
    with db() as conn:
        endpoint_row = conn.execute(
            "SELECT * FROM webhook_endpoints WHERE id = ?", (int(endpoint_id),)
        ).fetchone()
        if endpoint_row is None:
            raise NotFoundError("webhook_not_found", f"webhook {endpoint_id} not found")
        delivery_row = conn.execute(
            "SELECT * FROM webhook_deliveries WHERE id = ? AND endpoint_id = ?",
            (int(delivery_id), int(endpoint_id)),
        ).fetchone()
    if delivery_row is None:
        raise NotFoundError("delivery_not_found", f"delivery {delivery_id} not found")
    endpoint = _endpoint_from_row(
        endpoint_row, include_secret=True, include_previous_secret=True
    )
    delivery = dict(delivery_row)
    body = str(delivery.get("payload_json") or "").encode("utf-8")
    try:
        payload = json.loads(body.decode("utf-8"))
    except (ValueError, UnicodeDecodeError):
        payload = {}
    event = str(delivery.get("event") or payload.get("event") or "")
    event_id = str(
        delivery.get("event_id") or payload.get("id") or delivery.get("idempotency_key") or ""
    )
    if not event_id:
        event_id = "evt_" + secrets.token_hex(12)
    if not delivery.get("event_id") or not delivery.get("idempotency_key"):
        with db() as conn:
            conn.execute(
                "UPDATE webhook_deliveries SET event_id = ?, idempotency_key = ? "
                "WHERE id = ? AND (event_id IS NULL OR event_id = '' "
                "OR idempotency_key IS NULL OR idempotency_key = '')",
                (event_id, event_id, int(delivery["id"])),
            )
    headers = _delivery_headers(endpoint, event, body, event_id)
    return _attempt_delivery(
        endpoint,
        event,
        body,
        headers,
        int(delivery["id"]),
        event_id,
        base_attempts=int(delivery.get("attempts") or 0),
        replayed=True,
    )


def list_deliveries(endpoint_id: int, limit: int = 50, offset: int = 0) -> dict[str, Any]:
    limit = max(1, min(int(limit or 50), 200))
    offset = max(0, int(offset or 0))
    with db() as conn:
        exists = conn.execute(
            "SELECT 1 FROM webhook_endpoints WHERE id = ?", (int(endpoint_id),)
        ).fetchone()
        if exists is None:
            raise NotFoundError("webhook_not_found", f"webhook {endpoint_id} not found")
        total = conn.execute(
            "SELECT COUNT(*) FROM webhook_deliveries WHERE endpoint_id = ?", (int(endpoint_id),)
        ).fetchone()[0]
        rows = conn.execute(
            "SELECT id, endpoint_id, event, event_id, idempotency_key, status_code, error, "
            "error_type, error_retryable, response_bytes, attempts, created_at, delivered_at, "
            "last_attempt_at, replayed_at "
            "FROM webhook_deliveries WHERE endpoint_id = ? ORDER BY id DESC LIMIT ? OFFSET ?",
            (int(endpoint_id), limit, offset),
        ).fetchall()
    data: list[dict[str, Any]] = []
    for row in rows:
        item = dict(row)
        item["error_retryable"] = (
            None if item.get("error_retryable") is None else bool(item.get("error_retryable"))
        )
        item["delivered"] = item.get("delivered_at") is not None
        data.append(item)
    return {
        "endpoint_id": int(endpoint_id),
        "total": total,
        "page": offset // limit + 1,
        "limit": limit,
        "data": data,
    }
