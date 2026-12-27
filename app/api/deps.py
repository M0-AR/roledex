from typing import Any

from fastapi import Request, Response

from app.config import settings
from app.db import db
from app.service import credits
from app.service import keys as keys_service
from app.service.errors import ServiceError


def _valid_keys() -> set[str]:
    found: set[str] = set()
    if settings.api_key:
        found.add(settings.api_key)
    try:
        with db() as conn:
            rows = conn.execute(
                "SELECT key FROM api_keys WHERE disabled_at IS NULL"
            ).fetchall()
        found.update(row["key"] for row in rows if row["key"])
    except Exception:
        pass
    return found


def is_valid_key(token: str | None) -> bool:
    if not token:
        return False
    return keys_service.authenticate(token, touch=False) is not None


def extract_token(request: Request) -> str | None:
    auth = request.headers.get("authorization") or ""
    if auth.lower().startswith("bearer "):
        token = auth[7:].strip()
        if token:
            return token
    token = (request.headers.get("x-api-key") or "").strip()
    return token or None


def _principal(request: Request) -> dict[str, Any]:
    cached = getattr(request.state, "principal", None)
    if cached:
        return cached
    token = extract_token(request)
    if token:
        row = keys_service.authenticate(token, touch=False)
        if row is None:
            raise ServiceError("invalid_key", "invalid API key", 401)
        return row
    row = keys_service.authenticate(settings.api_key, touch=False)
    if row is None:
        raise ServiceError("invalid_key", "invalid API key", 401)
    return row


def require_auth(request: Request) -> None:
    token = extract_token(request)
    if token is None:
        if settings.auth_required:
            raise ServiceError("unauthorized", "missing or invalid API key", 401)
        row = keys_service.authenticate(settings.api_key, touch=True)
        if row is None:
            raise ServiceError("invalid_key", "invalid API key", 401)
        request.state.principal = row
        keys_service.enforce_rate_limit(settings.api_key)
        return
    row = keys_service.authenticate(token, touch=True)
    if row is None:
        raise ServiceError("invalid_key", "invalid API key", 401)
    request.state.principal = row
    keys_service.enforce_rate_limit(token)


def effective_key(request: Request) -> str:
    cached = getattr(request.state, "principal", None)
    if cached:
        return cached["key"]
    token = extract_token(request)
    if token:
        row = keys_service.authenticate(token, touch=False)
        if row is not None:
            return token
        raise ServiceError("invalid_key", "invalid API key", 401)
    return settings.api_key


def require_scope(scope: str):
    def checker(request: Request) -> None:
        row = _principal(request)
        if not keys_service.has_scope(row, scope):
            raise ServiceError(
                "insufficient_scope",
                f"API key lacks required scope: {scope}",
                403,
            )

    return checker


def require_operator(request: Request) -> None:
    if effective_key(request) != settings.api_key:
        raise ServiceError("forbidden", "operator key required", 403)


def charge_credits(request: Request, response: Response) -> None:
    key = effective_key(request)
    if not settings.credits_enabled:
        return
    route = request.scope.get("route")
    op = getattr(route, "operation_id", None) or getattr(route, "name", "") or ""
    cost = credits.CREDIT_COSTS.get(op, 0)
    if cost > 0:
        remaining = credits.charge(key, op, cost)
        request.state.credit_charge = {"key": key, "op": op, "cost": cost}
    else:
        remaining = credits.get_balance(key)
    response.headers["x-credits-remaining"] = str(remaining)
    if cost > 0:
        response.headers["x-credits-cost"] = str(cost)


def charge_dynamic(request: Request, response: Response, op: str, cost: int) -> int | None:
    if not settings.credits_enabled or cost <= 0:
        return None
    key = effective_key(request)
    remaining = credits.charge(key, op, cost)
    request.state.credit_charge = {"key": key, "op": op, "cost": cost}
    response.headers["x-credits-remaining"] = str(remaining)
    response.headers["x-credits-cost"] = str(cost)
    return remaining
