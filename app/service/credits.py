import secrets
from datetime import datetime, timezone
from typing import Any

from app.config import settings
from app.db import db, now_iso
from app.service.errors import ServiceError

CREDIT_COSTS: dict[str, int] = {
    "search_jobs": 1,
    "get_job": 1,
    "search_companies": 1,
    "get_company": 1,
    "ai_score": 0,
    "ai_classify": 0,
    "ai_extract": 0,
    "ai_write": 0,
    "list_leads": 0,
    "save_lead": 0,
    "list_lead_lists": 0,
    "create_lead_list": 0,
    "get_my_profile": 1,
    "search_people": 5,
    "get_person": 5,
    "get_person_posts": 3,
    "search_linkedin_companies": 5,
    "get_company_employees": 5,
    "get_company_posts": 3,
    "follow_company": 2,
    "list_connections": 1,
    "list_invitations": 1,
    "send_invitation": 10,
    "list_conversations": 1,
    "get_conversation": 1,
    "send_message": 3,
    "search_posts": 5,
    "get_post": 1,
    "get_post_reactions": 3,
    "react_to_post": 2,
    "comment_on_post": 5,
    "save_job": 1,
    "list_accounts": 0,
}


def ensure_key(conn: Any, key: str) -> None:
    row = conn.execute("SELECT credits FROM api_keys WHERE key = ?", (key,)).fetchone()
    if row is not None:
        return
    if key == settings.api_key:
        conn.execute(
            "INSERT INTO api_keys (key, key_id, name, credits, created_at) VALUES (?, ?, ?, ?, ?)",
            (key, "key_" + secrets.token_hex(6), "local", int(settings.free_credits), now_iso()),
        )
        return
    raise ServiceError("invalid_key", "invalid API key", 401)


def get_balance(key: str) -> int:
    with db() as conn:
        ensure_key(conn, key)
        row = conn.execute("SELECT credits FROM api_keys WHERE key = ?", (key,)).fetchone()
        return int(row["credits"])


def _check_quotas(conn: Any, key: str, cost: int) -> None:
    row = conn.execute(
        "SELECT daily_credit_limit, monthly_credit_limit FROM api_keys WHERE key = ?",
        (key,),
    ).fetchone()
    if row is None:
        return
    now = datetime.now(timezone.utc)
    limits = (
        ("daily_credit_limit", row["daily_credit_limit"], now.strftime("%Y-%m-%dT00:00:00Z")),
        ("monthly_credit_limit", row["monthly_credit_limit"], now.strftime("%Y-%m-01T00:00:00Z")),
    )
    for field, limit, start in limits:
        if limit is None or int(limit) <= 0:
            continue
        spent = int(
            conn.execute(
                "SELECT COALESCE(SUM(cost), 0) FROM credit_events "
                "WHERE key = ? AND created_at >= ?",
                (key, start),
            ).fetchone()[0]
        )
        if spent + cost > int(limit):
            label = field.replace("credit_limit", "").replace("_", " ")
            raise ServiceError(
                "quota_exceeded",
                f"{label} credit quota exceeded: {spent}/{int(limit)} used, this operation costs {cost}",
                429,
            )


def ensure_credits(key: str, cost: int) -> None:
    if not settings.credits_enabled or cost <= 0:
        return
    with db() as conn:
        ensure_key(conn, key)
        _check_quotas(conn, key, cost)
        row = conn.execute("SELECT credits FROM api_keys WHERE key = ?", (key,)).fetchone()
        balance = int(row["credits"])
    if balance < cost:
        raise ServiceError(
            "out_of_credits",
            f"out of credits: this operation costs {cost}, your balance is {balance}",
            402,
        )


def charge(key: str, op: str, cost: int = 1, conn: Any = None) -> int:
    if not settings.credits_enabled or cost <= 0:
        return get_balance(key)
    cost = int(cost)

    def _charge(connection: Any) -> int:
        ensure_key(connection, key)
        _check_quotas(connection, key, cost)
        cur = connection.execute(
            "UPDATE api_keys SET credits = credits - ? WHERE key = ? AND credits >= ?",
            (cost, key, cost),
        )
        if cur.rowcount == 0:
            row = connection.execute("SELECT credits FROM api_keys WHERE key = ?", (key,)).fetchone()
            balance = int(row["credits"]) if row else 0
            raise ServiceError(
                "out_of_credits",
                f"out of credits: this operation costs {cost}, your balance is {balance}",
                402,
            )
        row = connection.execute("SELECT credits FROM api_keys WHERE key = ?", (key,)).fetchone()
        balance = int(row["credits"])
        connection.execute(
            "INSERT INTO credit_events (key, op, cost, balance_after, created_at) VALUES (?, ?, ?, ?, ?)",
            (key, op, cost, balance, now_iso()),
        )
        return balance

    if conn is not None:
        return _charge(conn)
    with db() as connection:
        return _charge(connection)


def refund(key: str, op: str, cost: int) -> int:
    if not settings.credits_enabled or cost <= 0:
        return get_balance(key)
    with db() as conn:
        ensure_key(conn, key)
        conn.execute("UPDATE api_keys SET credits = credits + ? WHERE key = ?", (int(cost), key))
        balance = int(conn.execute("SELECT credits FROM api_keys WHERE key = ?", (key,)).fetchone()["credits"])
        conn.execute(
            "INSERT INTO credit_events (key, op, cost, balance_after, created_at) VALUES (?, ?, ?, ?, ?)",
            (key, f"{op}:refund", -int(cost), balance, now_iso()),
        )
        return balance


def history(key: str, limit: int = 50) -> dict[str, Any]:
    limit = max(1, min(int(limit or 50), 200))
    with db() as conn:
        ensure_key(conn, key)
        row = conn.execute("SELECT credits FROM api_keys WHERE key = ?", (key,)).fetchone()
        events = [
            dict(item)
            for item in conn.execute(
                "SELECT id, op, cost, balance_after, created_at FROM credit_events "
                "WHERE key = ? ORDER BY id DESC LIMIT ?",
                (key, limit),
            ).fetchall()
        ]
    return {"credits": int(row["credits"]), "events": events}


def mask_key(key: str) -> str:
    if len(key) <= 10:
        return key[:3] + "…" + key[-2:]
    return key[:6] + "…" + key[-4:]


def usage(key: str, limit: int = 50) -> dict[str, Any]:
    limit = max(1, min(int(limit or 50), 200))
    with db() as conn:
        ensure_key(conn, key)
        account = conn.execute(
            "SELECT key, name, credits, created_at FROM api_keys WHERE key = ?", (key,)
        ).fetchone()
        totals = conn.execute(
            "SELECT COUNT(*) AS events, "
            "COALESCE(SUM(CASE WHEN cost > 0 THEN cost ELSE 0 END), 0) AS spent, "
            "COALESCE(SUM(CASE WHEN cost < 0 THEN -cost ELSE 0 END), 0) AS refunded "
            "FROM credit_events WHERE key = ?",
            (key,),
        ).fetchone()
        operations = [
            dict(row)
            for row in conn.execute(
                "SELECT op, COUNT(*) AS calls, COALESCE(SUM(cost), 0) AS credits "
                "FROM credit_events WHERE key = ? GROUP BY op ORDER BY credits DESC, op",
                (key,),
            ).fetchall()
        ]
        recent = [
            dict(row)
            for row in conn.execute(
                "SELECT id, op, cost, balance_after, created_at FROM credit_events "
                "WHERE key = ? ORDER BY id DESC LIMIT ?",
                (key, limit),
            ).fetchall()
        ]
    return {
        "key": mask_key(key),
        "name": account["name"],
        "credits": int(account["credits"]),
        "credits_enabled": bool(settings.credits_enabled),
        "totals": {
            "events": int(totals["events"]),
            "spent": int(totals["spent"]),
            "refunded": int(totals["refunded"]),
            "net": int(totals["spent"]) - int(totals["refunded"]),
        },
        "by_operation": operations,
        "recent_events": recent,
    }


def create_key(name: str, credits: int | None = None) -> dict[str, Any]:
    clean = (name or "").strip() or "key"
    amount = int(settings.free_credits if credits is None else credits)
    key = "lf_" + secrets.token_hex(16)
    with db() as conn:
        conn.execute(
            "INSERT INTO api_keys (key, key_id, name, credits, created_at) VALUES (?, ?, ?, ?, ?)",
            (key, "key_" + secrets.token_hex(6), clean, amount, now_iso()),
        )
    return {"key": key, "name": clean, "credits": amount, "created_at": now_iso()}
