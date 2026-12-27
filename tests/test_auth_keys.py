import json
from urllib.parse import urlsplit

from fastapi.testclient import TestClient

from app.config import settings
from app.main import create_app
from app.service import keys as keys_service


def _bearer(key: str) -> dict[str, str]:
    return {"Authorization": f"Bearer {key}"}


def _mcp_headers(key: str | None = None) -> dict[str, str]:
    headers = {"Accept": "application/json, text/event-stream", "Content-Type": "application/json"}
    if key:
        headers["Authorization"] = f"Bearer {key}"
    return headers


def _initialize_body() -> dict:
    return {
        "jsonrpc": "2.0",
        "id": 1,
        "method": "initialize",
        "params": {
            "protocolVersion": "2025-03-26",
            "capabilities": {},
            "clientInfo": {"name": "probe", "version": "1"},
        },
    }


def _tool_call(name: str, arguments: dict) -> dict:
    return {
        "jsonrpc": "2.0",
        "id": 2,
        "method": "tools/call",
        "params": {"name": name, "arguments": arguments},
    }


def test_operator_key_lifecycle(fresh_db, monkeypatch):
    monkeypatch.setattr(settings, "auth_required", True)
    app = create_app()
    op = _bearer(settings.api_key)
    with TestClient(app) as client:
        assert client.get("/v1/keys").status_code == 401

        created = client.post(
            "/v1/keys",
            headers=op,
            json={
                "name": "jobs-only",
                "credits": 10,
                "scopes": ["jobs:read"],
                "rate_limit_per_minute": 50,
                "daily_credit_limit": 5,
            },
        )
        assert created.status_code == 201
        record = created.json()
        key_id, raw_key = record["id"], record["key"]
        assert key_id.startswith("key_")
        assert raw_key.startswith("lf_")
        assert record["scopes"] == ["jobs:read"]

        listed = client.get("/v1/keys", headers=op)
        assert listed.status_code == 200
        body = listed.json()
        entry = next(item for item in body["data"] if item["id"] == key_id)
        assert entry["key"] != raw_key
        assert entry["key"].startswith(raw_key[:6])
        assert raw_key not in json.dumps(body)
        assert entry["scopes"] == ["jobs:read"]
        assert entry["daily_credit_limit"] == 5
        assert entry["is_operator"] is False

        limited = _bearer(raw_key)
        jobs = client.get("/v1/jobs", headers=limited)
        assert jobs.status_code == 200
        after_use = client.get("/v1/keys", headers=op).json()
        used = next(item for item in after_use["data"] if item["id"] == key_id)
        assert used["last_used_at"] is not None

        for path in ("/v1/keys", "/v1/dataset", "/v1/webhooks", "/v1/accounts"):
            forbidden = client.get(path, headers=limited)
            assert forbidden.status_code == 403, path
            assert forbidden.json()["error"]["code"] in {"forbidden", "insufficient_scope"}

        rotated = client.post(f"/v1/keys/{key_id}/rotate", headers=op)
        assert rotated.status_code == 200
        new_key = rotated.json()["key"]
        assert new_key != raw_key
        assert rotated.json()["id"] == key_id
        assert client.get("/v1/jobs", headers=limited).status_code == 401
        assert client.get("/v1/jobs", headers=_bearer(new_key)).status_code == 200
        listed_after_rotate = client.get("/v1/keys", headers=op)
        assert new_key not in listed_after_rotate.text
        assert raw_key not in listed_after_rotate.text

        revoked = client.post(f"/v1/keys/{key_id}/revoke", headers=op)
        assert revoked.status_code == 200
        assert revoked.json()["active"] is False
        assert revoked.json()["disabled_at"] is not None
        after_revoke = client.get("/v1/jobs", headers=_bearer(new_key))
        assert after_revoke.status_code == 401
        assert after_revoke.json()["error"]["code"] == "invalid_key"

        operator_entry = next(item for item in after_use["data"] if item["is_operator"])
        assert client.post(f"/v1/keys/{operator_entry['id']}/rotate", headers=op).status_code == 403
        assert client.post(f"/v1/keys/{operator_entry['id']}/revoke", headers=op).status_code == 403

        expired = client.post(
            "/v1/keys",
            headers=op,
            json={"name": "expired", "scopes": ["jobs:read"], "expires_at": "2000-01-01T00:00:00Z"},
        )
        assert expired.status_code == 201
        assert expired.json()["active"] is False
        expired_call = client.get("/v1/jobs", headers=_bearer(expired.json()["key"]))
        assert expired_call.status_code == 401
        assert expired_call.json()["error"]["code"] == "invalid_key"


def test_rest_scope_matrix(fresh_db, monkeypatch):
    monkeypatch.setattr(settings, "auth_required", True)
    app = create_app()
    op = _bearer(settings.api_key)
    with TestClient(app) as client:
        assert client.get("/v1/jobs").status_code == 401
        keys = {}
        for scope in keys_service.ALL_SCOPES:
            res = client.post(
                "/v1/keys",
                headers=op,
                json={"name": scope, "credits": 100, "scopes": [scope]},
            )
            assert res.status_code == 201
            keys[scope] = res.json()["key"]

        checks = {
            "jobs:read": "/v1/jobs",
            "datasets:read": "/v1/dataset",
            "webhooks:manage": "/v1/webhooks",
            "account:write": "/v1/accounts",
        }
        for scope, key in keys.items():
            headers = _bearer(key)
            for required, path in checks.items():
                res = client.get(path, headers=headers)
                if required == scope:
                    assert res.status_code == 200, (scope, path, res.text)
                else:
                    assert res.status_code == 403, (scope, path, res.status_code)
                    assert res.json()["error"]["code"] == "insufficient_scope"

        for path in ("/v1/stats", "/v1/companies", "/v1/leads", "/v1/quality"):
            assert client.get(path, headers=_bearer(keys["jobs:read"])).status_code == 200


def test_per_key_rate_limit_and_credit_quotas(fresh_db, monkeypatch):
    monkeypatch.setattr(settings, "auth_required", True)
    app = create_app()
    op = _bearer(settings.api_key)
    with TestClient(app) as client:
        rate = client.post(
            "/v1/keys",
            headers=op,
            json={"name": "rate", "credits": 20, "scopes": ["jobs:read"], "rate_limit_per_minute": 2},
        ).json()
        rate_headers = _bearer(rate["key"])
        assert client.get("/v1/jobs", headers=rate_headers).status_code == 200
        assert client.get("/v1/jobs", headers=rate_headers).status_code == 200
        limited = client.get("/v1/jobs", headers=rate_headers)
        assert limited.status_code == 429
        assert limited.json()["error"]["code"] == "rate_limited"

        daily = client.post(
            "/v1/keys",
            headers=op,
            json={
                "name": "daily",
                "credits": 20,
                "scopes": ["jobs:read"],
                "rate_limit_per_minute": 0,
                "daily_credit_limit": 1,
            },
        ).json()
        daily_headers = _bearer(daily["key"])
        assert client.get("/v1/jobs", headers=daily_headers).status_code == 200
        over_daily = client.get("/v1/jobs", headers=daily_headers)
        assert over_daily.status_code == 429
        assert over_daily.json()["error"]["code"] == "quota_exceeded"
        assert "daily" in over_daily.json()["error"]["message"]

        monthly = client.post(
            "/v1/keys",
            headers=op,
            json={
                "name": "monthly",
                "credits": 20,
                "scopes": ["jobs:read"],
                "rate_limit_per_minute": 0,
                "monthly_credit_limit": 1,
            },
        ).json()
        monthly_headers = _bearer(monthly["key"])
        assert client.get("/v1/jobs", headers=monthly_headers).status_code == 200
        over_monthly = client.get("/v1/jobs", headers=monthly_headers)
        assert over_monthly.status_code == 429
        assert over_monthly.json()["error"]["code"] == "quota_exceeded"
        assert "monthly" in over_monthly.json()["error"]["message"]


def test_mcp_auth_scopes_challenge_and_metadata(fresh_db, monkeypatch):
    monkeypatch.setattr(settings, "auth_required", True)
    limited = keys_service.create_key(
        "jobs", scopes=["jobs:read"], credits=20, rate_limit_per_minute=50
    )
    account = keys_service.create_key(
        "account", scopes=["account:write"], credits=100, rate_limit_per_minute=50
    )
    wrong_audience = keys_service.create_key("wrong-aud", scopes=["jobs:read"], audience="other")
    no_scope = keys_service.create_key("none", scopes=[], credits=10, rate_limit_per_minute=50)
    throttled = keys_service.create_key("mcp-rate", scopes=["jobs:read"], rate_limit_per_minute=1)
    app = create_app()
    with TestClient(app) as client:
        init = _initialize_body()
        missing = client.post("/mcp", json=init, headers=_mcp_headers())
        assert missing.status_code == 401
        assert f'resource_metadata="{settings.mcp_resource_metadata_url}"' in missing.headers.get("www-authenticate", "")
        missing_slash = client.post("/mcp/", json=init, headers=_mcp_headers())
        assert missing_slash.status_code == 401
        challenge = missing.headers.get("www-authenticate", "")
        assert challenge.startswith("Bearer")
        assert f'resource_metadata="{settings.mcp_resource_metadata_url}"' in challenge

        invalid = client.post("/mcp/", json=init, headers=_mcp_headers("wrong-key"))
        assert invalid.status_code == 401
        assert "invalid_token" in invalid.headers.get("www-authenticate", "")

        x_api_key = dict(_mcp_headers())
        x_api_key["X-Api-Key"] = limited["key"]
        rejected_header = client.post("/mcp", json=init, headers=x_api_key)
        assert rejected_header.status_code == 401

        wrong_aud = client.post("/mcp/", json=init, headers=_mcp_headers(wrong_audience["key"]))
        assert wrong_aud.status_code == 401

        valid = client.post("/mcp", json=init, headers=_mcp_headers(limited["key"]))
        assert valid.status_code == 200
        assert "protocolVersion" in valid.text

        allowed = client.post(
            "/mcp",
            json=_tool_call("search_jobs", {"limit": 1}),
            headers=_mcp_headers(limited["key"]),
        )
        assert allowed.status_code == 200
        assert '"isError":false' in allowed.text

        mismatch = client.post(
            "/mcp/",
            json=_tool_call("list_accounts", {}),
            headers=_mcp_headers(limited["key"]),
        )
        assert mismatch.status_code == 403
        assert mismatch.json()["error"]["code"] == "insufficient_scope"
        assert mismatch.json()["error"]["required_scope"] == "account:write"
        denied_challenge = mismatch.headers.get("www-authenticate", "")
        assert 'error="insufficient_scope"' in denied_challenge
        assert 'scope="account:write"' in denied_challenge
        assert f'resource_metadata="{settings.mcp_resource_metadata_url}"' in denied_challenge

        export_mismatch = client.post(
            "/mcp/",
            json=_tool_call("export_slice", {"format": "csv"}),
            headers=_mcp_headers(limited["key"]),
        )
        assert export_mismatch.status_code == 403
        assert export_mismatch.json()["error"]["required_scope"] == "datasets:read"

        account_mismatch = client.post(
            "/mcp/",
            json=_tool_call("search_jobs", {"limit": 1}),
            headers=_mcp_headers(account["key"]),
        )
        assert account_mismatch.status_code == 403
        assert account_mismatch.json()["error"]["required_scope"] == "jobs:read"

        no_scope_call = client.post(
            "/mcp/",
            json=_tool_call("search_jobs", {"limit": 1}),
            headers=_mcp_headers(no_scope["key"]),
        )
        assert no_scope_call.status_code == 403
        assert no_scope_call.json()["error"]["code"] == "insufficient_scope"

        needs_confirm = client.post(
            "/mcp/",
            json=_tool_call("add_watchlist", {"name": "phase1", "keywords": "data engineer"}),
            headers=_mcp_headers(limited["key"]),
        )
        assert needs_confirm.status_code == 200
        assert '"isError":true' in needs_confirm.text
        assert "confirm=true" in needs_confirm.text

        confirmed = client.post(
            "/mcp/",
            json=_tool_call(
                "add_watchlist",
                {"name": "phase1", "keywords": "data engineer", "confirm": True},
            ),
            headers=_mcp_headers(limited["key"]),
        )
        assert confirmed.status_code == 200
        assert '"isError":false' in confirmed.text
        assert "phase1" in confirmed.text

        assert client.post("/mcp/", json=init, headers=_mcp_headers(throttled["key"])).status_code == 200
        rate_limited = client.post("/mcp/", json=init, headers=_mcp_headers(throttled["key"]))
        assert rate_limited.status_code == 429
        assert rate_limited.json()["error"]["code"] == "rate_limited"

        for path in (
            "/.well-known/oauth-protected-resource/mcp",
            "/.well-known/oauth-protected-resource",
        ):
            metadata = client.get(path)
            assert metadata.status_code == 200, path
            payload = metadata.json()
            assert payload["resource"] == settings.mcp_resource_url
            assert payload["authorization_servers"] == [settings.mcp_authorization_server_url]
            assert payload["scopes_supported"] == list(keys_service.ALL_SCOPES)
            assert payload["bearer_methods_supported"] == ["header"]

        resource_metadata_path = urlsplit(settings.mcp_resource_metadata_url).path
        assert client.get(resource_metadata_path).status_code == 200


def test_legacy_api_keys_schema_migration(tmp_path, monkeypatch):
    import sqlite3

    from app.db import init_db

    legacy_path = tmp_path / "legacy.db"
    conn = sqlite3.connect(legacy_path)
    conn.execute(
        "CREATE TABLE api_keys (key TEXT PRIMARY KEY, name TEXT, "
        "credits INTEGER NOT NULL DEFAULT 1000000, created_at TEXT NOT NULL)"
    )
    conn.execute(
        "INSERT INTO api_keys (key, name, credits, created_at) VALUES (?, ?, ?, ?)",
        ("legacy-key", "legacy", 42, "2026-01-01T00:00:00Z"),
    )
    conn.commit()
    conn.close()

    monkeypatch.setattr(settings, "db_path", legacy_path)
    monkeypatch.setattr(settings, "data_dir", tmp_path / "data")
    init_db()
    check = sqlite3.connect(legacy_path)
    check.row_factory = sqlite3.Row
    columns = {row["name"] for row in check.execute("PRAGMA table_info(api_keys)").fetchall()}
    row = check.execute("SELECT * FROM api_keys WHERE key = 'legacy-key'").fetchone()
    tables = {
        row["name"]
        for row in check.execute("SELECT name FROM sqlite_master WHERE type = 'table'").fetchall()
    }
    check.close()
    assert {
        "key_id",
        "disabled_at",
        "last_used_at",
        "expires_at",
        "scopes",
        "rate_limit_per_minute",
        "daily_credit_limit",
        "monthly_credit_limit",
        "audience",
    } <= columns
    assert row["key_id"].startswith("key_")
    assert row["credits"] == 42
    assert "api_rate_events" in tables
