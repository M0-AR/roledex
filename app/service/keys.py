import json
import secrets
import time
from datetime import datetime, timezone
from typing import Any

from app.config import settings
from app.db import db, now_iso
from app.service.errors import NotFoundError, ServiceError

SCOPE_JOBS_READ = "jobs:read"
SCOPE_DATASETS_READ = "datasets:read"
SCOPE_WEBHOOKS_MANAGE = "webhooks:manage"
SCOPE_ACCOUNT_WRITE = "account:write"
ALL_SCOPES = (
    SCOPE_JOBS_READ,
    SCOPE_DATASETS_READ,
    SCOPE_WEBHOOKS_MANAGE,
    SCOPE_ACCOUNT_WRITE,
)


def generate_key() -> str:
    return "lf_" + secrets.token_hex(16)


def generate_key_id() -> str:
    return "key_" + secrets.token_hex(6)


def mask_key(key: str) -> str:
    if len(key) <= 10:
        return key[:3] + "…" + key[-2:]
    return key[:6] + "…" + key[-4:]


def normalize_scopes(scopes: Any) -> list[str]:
    if scopes is None or scopes == "*":
        return list(ALL_SCOPES)
    if isinstance(scopes, str):
        raw: Any = scopes.strip()
        if not raw or raw == "*":
            return list(ALL_SCOPES)
        if raw.startswith("["):
            try:
                raw = json.loads(raw)
            except json.JSONDecodeError:
                raw = [part.strip() for part in raw.split(",") if part.strip()]
        else:
            raw = [part.strip() for part in raw.replace(",", " ").split() if part.strip()]
    else:
        raw = list(scopes)
    if "*" in raw:
        return list(ALL_SCOPES)
    clean: list[str] = []
    for scope in raw:
        value = str(scope).strip()
        if value not in ALL_SCOPES:
            raise ServiceError(
                "validation_error",
                f"unknown scope: {value}; valid scopes are {', '.join(ALL_SCOPES)}",
                422,
            )
        if value not in clean:
            clean.append(value)
    return clean


def record_scopes(row: dict[str, Any]) -> list[str]:
    raw = row.get("scopes")
    if raw is None or raw == "":
        return list(ALL_SCOPES)
    if isinstance(raw, list):
        values = raw
    else:
        try:
            values = json.loads(raw)
        except (TypeError, json.JSONDecodeError):
            return []
    if values == "*":
        return list(ALL_SCOPES)
    if not isinstance(values, list):
        return []
    if "*" in values:
        return list(ALL_SCOPES)
    return [str(item) for item in values if str(item) in ALL_SCOPES]


def has_scope(row: dict[str, Any], scope: str) -> bool:
    return scope in record_scopes(row)


def _parse_timestamp(value: str) -> datetime:
    parsed = datetime.fromisoformat(value.strip().replace("Z", "+00:00"))
    if parsed.tzinfo is None:
        parsed = parsed.replace(tzinfo=timezone.utc)
    return parsed.astimezone(timezone.utc)


def normalize_expiry(value: str | None) -> str | None:
    if value is None:
        return None
    text = str(value).strip()
    if not text:
        return None
    try:
        parsed = _parse_timestamp(text)
    except ValueError:
        raise ServiceError("validation_error", "expires_at must be an ISO-8601 timestamp", 422)
    return parsed.isoformat(timespec="seconds").replace("+00:00", "Z")


def is_expired(value: str | None) -> bool:
    if not value:
        return False
    try:
        return _parse_timestamp(value) <= datetime.now(timezone.utc)
    except ValueError:
        return True


def expiry_epoch(value: str | None) -> int | None:
    if not value:
        return None
    try:
        return int(_parse_timestamp(value).timestamp())
    except ValueError:
        return 0


def _non_negative(value: int | None, field: str) -> int | None:
    if value is None:
        return None
    amount = int(value)
    if amount < 0:
        raise ServiceError("validation_error", f"{field} must be >= 0", 422)
    return amount


def _backfill_key_id(conn: Any, row: Any, token: str) -> Any:
    if row is None or row["key_id"]:
        return row
    conn.execute(
        "UPDATE api_keys SET key_id = ? WHERE key = ?",
        (generate_key_id(), token),
    )
    return conn.execute("SELECT * FROM api_keys WHERE key = ?", (token,)).fetchone()


def _ensure_operator_row(conn: Any) -> Any:
    if not settings.api_key:
        return None
    row = conn.execute("SELECT * FROM api_keys WHERE key = ?", (settings.api_key,)).fetchone()
    if row is None:
        conn.execute(
            "INSERT INTO api_keys (key, key_id, name, credits, created_at) VALUES (?, ?, ?, ?, ?)",
            (
                settings.api_key,
                generate_key_id(),
                "local",
                int(settings.free_credits),
                now_iso(),
            ),
        )
        row = conn.execute("SELECT * FROM api_keys WHERE key = ?", (settings.api_key,)).fetchone()
    return _backfill_key_id(conn, row, settings.api_key)


def authenticate(
    token: str | None,
    *,
    touch: bool = False,
    check_audience: bool = False,
) -> dict[str, Any] | None:
    if not token:
        return None
    with db() as conn:
        row = conn.execute("SELECT * FROM api_keys WHERE key = ?", (token,)).fetchone()
        if row is None and token == settings.api_key:
            row = _ensure_operator_row(conn)
        row = _backfill_key_id(conn, row, token)
        if row is None:
            return None
        record = dict(row)
        if record.get("disabled_at"):
            return None
        if is_expired(record.get("expires_at")):
            return None
        if check_audience and record.get("audience") and record["audience"] != settings.mcp_audience:
            return None
        if touch:
            conn.execute(
                "UPDATE api_keys SET last_used_at = ? WHERE key = ?",
                (now_iso(), token),
            )
            record["last_used_at"] = now_iso()
        return record


def public_record(row: dict[str, Any], *, reveal: bool = False) -> dict[str, Any]:
    return {
        "id": row.get("key_id"),
        "key": row["key"] if reveal else mask_key(row["key"]),
        "name": row.get("name"),
        "credits": int(row.get("credits") or 0),
        "active": not bool(row.get("disabled_at")) and not is_expired(row.get("expires_at")),
        "disabled_at": row.get("disabled_at"),
        "last_used_at": row.get("last_used_at"),
        "expires_at": row.get("expires_at"),
        "created_at": row.get("created_at"),
        "scopes": record_scopes(row),
        "rate_limit_per_minute": row.get("rate_limit_per_minute"),
        "daily_credit_limit": row.get("daily_credit_limit"),
        "monthly_credit_limit": row.get("monthly_credit_limit"),
        "audience": row.get("audience"),
        "is_operator": row["key"] == settings.api_key,
    }


def create_key(
    name: str = "key",
    *,
    credits: int | None = None,
    scopes: Any = None,
    rate_limit_per_minute: int | None = None,
    daily_credit_limit: int | None = None,
    monthly_credit_limit: int | None = None,
    expires_at: str | None = None,
    audience: str | None = None,
) -> dict[str, Any]:
    clean = (name or "").strip() or "key"
    amount = int(settings.free_credits if credits is None else credits)
    if amount < 0:
        raise ServiceError("validation_error", "credits must be >= 0", 422)
    scope_list = normalize_scopes(scopes)
    rate_limit = _non_negative(rate_limit_per_minute, "rate_limit_per_minute")
    daily_limit = _non_negative(daily_credit_limit, "daily_credit_limit")
    monthly_limit = _non_negative(monthly_credit_limit, "monthly_credit_limit")
    expiry = normalize_expiry(expires_at)
    audience_value = (audience or "").strip() or settings.mcp_audience
    key = generate_key()
    key_id = generate_key_id()
    created = now_iso()
    with db() as conn:
        conn.execute(
            "INSERT INTO api_keys "
            "(key, key_id, name, credits, created_at, expires_at, scopes, "
            "rate_limit_per_minute, daily_credit_limit, monthly_credit_limit, audience) "
            "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
            (
                key,
                key_id,
                clean,
                amount,
                created,
                expiry,
                json.dumps(scope_list),
                rate_limit,
                daily_limit,
                monthly_limit,
                audience_value,
            ),
        )
        row = conn.execute("SELECT * FROM api_keys WHERE key = ?", (key,)).fetchone()
    return public_record(dict(row), reveal=True)


def list_keys() -> dict[str, Any]:
    with db() as conn:
        _ensure_operator_row(conn)
        rows = conn.execute("SELECT * FROM api_keys ORDER BY created_at, key_id").fetchall()
        for row in rows:
            if not row["key_id"]:
                _backfill_key_id(conn, row, row["key"])
        rows = conn.execute("SELECT * FROM api_keys ORDER BY created_at, key_id").fetchall()
    data = [public_record(dict(row)) for row in rows]
    return {"total": len(data), "data": data}


def _find_key(conn: Any, key_id: str) -> Any:
    row = conn.execute("SELECT * FROM api_keys WHERE key_id = ?", (key_id,)).fetchone()
    if row is None:
        raise NotFoundError("key_not_found", f"API key {key_id} not found")
    return row


def _reject_operator(row: Any, action: str) -> None:
    if row["key"] == settings.api_key:
        raise ServiceError(
            "operator_key_protected",
            f"the operator key cannot be {action}; change ROLEDEX_API_KEY instead",
            403,
        )


def rotate_key(key_id: str) -> dict[str, Any]:
    with db() as conn:
        row = _find_key(conn, key_id)
        _reject_operator(row, "rotated")
        if row["disabled_at"]:
            raise ServiceError("key_disabled", "revoked keys cannot be rotated; create a new key", 409)
        old_key = row["key"]
        new_key = generate_key()
        conn.execute(
            "UPDATE api_keys SET key = ?, last_used_at = NULL WHERE key_id = ?",
            (new_key, key_id),
        )
        conn.execute("DELETE FROM api_rate_events WHERE key = ?", (old_key,))
        updated = conn.execute("SELECT * FROM api_keys WHERE key_id = ?", (key_id,)).fetchone()
    return public_record(dict(updated), reveal=True)


def revoke_key(key_id: str) -> dict[str, Any]:
    with db() as conn:
        row = _find_key(conn, key_id)
        _reject_operator(row, "revoked")
        if not row["disabled_at"]:
            conn.execute(
                "UPDATE api_keys SET disabled_at = ? WHERE key_id = ?",
                (now_iso(), key_id),
            )
        updated = conn.execute("SELECT * FROM api_keys WHERE key_id = ?", (key_id,)).fetchone()
    return public_record(dict(updated))


def enforce_rate_limit(key: str) -> None:
    now = time.time()
    with db() as conn:
        row = conn.execute(
            "SELECT rate_limit_per_minute FROM api_keys WHERE key = ?", (key,)
        ).fetchone()
        if row is None:
            return
        limit = row["rate_limit_per_minute"]
        if limit is None:
            limit = settings.rate_limit_per_minute
        limit = int(limit or 0)
        if limit <= 0:
            return
        cutoff = now - 60.0
        conn.execute("DELETE FROM api_rate_events WHERE key = ? AND ts < ?", (key, cutoff))
        used = conn.execute(
            "SELECT COUNT(*) FROM api_rate_events WHERE key = ? AND ts >= ?",
            (key, cutoff),
        ).fetchone()[0]
        if used >= limit:
            raise ServiceError(
                "rate_limited",
                f"rate limit exceeded: {limit} requests per minute",
                429,
            )
        conn.execute("INSERT INTO api_rate_events (key, ts) VALUES (?, ?)", (key, now))


def protected_resource_metadata() -> dict[str, Any]:
    return {
        "resource": settings.mcp_resource_url,
        "authorization_servers": [settings.mcp_authorization_server_url],
        "scopes_supported": list(ALL_SCOPES),
        "bearer_methods_supported": ["header"],
        "resource_name": settings.app_name,
        "resource_documentation": f"{settings.public_base_url}/llms.txt",
    }
