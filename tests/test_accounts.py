from datetime import datetime, timedelta, timezone

import pytest
from fastapi.testclient import TestClient
from fastmcp import Client

from app.config import settings
from app.db import db
from app.main import create_app
from app.mcp_server import build_mcp
from app.service import accounts as accounts_service
from app.service import credits
from tests.test_api import seed_jobs


class FakeResponse:
    def __init__(self, payload: dict):
        self._payload = payload

    def raise_for_status(self):
        return None

    def json(self):
        return self._payload


@pytest.fixture()
def client(fresh_db):
    app = create_app()
    with TestClient(app) as test_client:
        yield test_client


def _call(client, method, path, cost=0, **kwargs):
    res = client.request(method, path, **kwargs)
    assert res.status_code == 200, res.text
    if cost:
        assert res.headers.get("x-credits-cost") == str(cost)
    assert "x-credits-remaining" in res.headers
    return res


def test_account_rest_flow_charges_credits(client):
    seed_jobs()
    remaining = int(_call(client, "GET", "/v1/accounts").headers["x-credits-remaining"])
    accounts = _call(client, "GET", "/v1/accounts").json()["data"]
    assert accounts[0]["account_id"] == "acc_local"
    assert accounts[0]["limits"]["messages"]["daily_limit"] == 10

    def spend(method, path, cost, **kwargs):
        nonlocal remaining
        res = _call(client, method, path, cost=cost, **kwargs)
        remaining -= cost
        assert int(res.headers["x-credits-remaining"]) == remaining
        return res.json()

    assert spend("GET", "/v1/accounts/acc_local/me", 1)["account_id"] == "acc_local"
    people = spend("GET", "/v1/people?limit=10", 5)
    assert people["total"] > 10
    person = people["data"][0]
    detail = spend("GET", f"/v1/people/{person['public_id']}", 5)
    assert detail["experience"] and detail["skills"]
    spend("GET", f"/v1/people/{person['public_id']}/posts", 3)

    companies = spend("GET", "/v1/linkedin/companies?q=Aurora", 5)
    assert companies["total"] == 1
    cid = companies["data"][0]["company_id"]
    assert spend("GET", f"/v1/companies/{cid}/employees", 5)["total"] >= 3
    assert spend("GET", f"/v1/companies/{cid}/posts", 3)["total"] >= 2
    assert spend("POST", f"/v1/companies/{cid}/follow", 2)["followed"] is True

    posts = spend("GET", "/v1/posts?limit=10", 5)
    post_id = posts["data"][0]["post_id"]
    assert spend("GET", f"/v1/posts/{post_id}", 1)["post_id"] == post_id
    assert spend("GET", f"/v1/posts/{post_id}/reactions", 3)["total"] >= 5
    assert spend("POST", f"/v1/posts/{post_id}/reactions", 2, json={"reaction": "celebrate"})["reaction"] == "celebrate"
    assert spend("POST", f"/v1/posts/{post_id}/comments", 5, json={"comment": "nice"})["comment"] == "nice"

    connections = spend("GET", "/v1/connections", 1)
    assert connections["total"] == 3
    connected_id = connections["data"][0]["public_id"]
    invitations = spend("GET", "/v1/invitations", 1)
    received = [i for i in invitations["data"] if i["direction"] == "received"]
    assert received
    target_id = received[0]["person_id"]
    sent = spend("POST", "/v1/invitations", 10, json={"person_id": target_id, "message": "hello"})
    assert sent["direction"] == "sent"

    conversations = spend("GET", "/v1/conversations", 1)
    convo_id = conversations["data"][0]["conversation_id"]
    assert spend("GET", f"/v1/conversations/{convo_id}", 1)["messages"]
    message = spend("POST", "/v1/messages", 3, json={"person_id": connected_id, "message": "Hi there"})
    assert message["body"] == "Hi there"
    assert spend("POST", "/v1/jobs/1001/save", 1)["saved"] is True

    missing = client.post("/v1/jobs/999999/save")
    assert missing.status_code == 404


def test_credit_exhaustion_and_dynamic_ai(client, monkeypatch):
    seed_jobs()
    key = credits.create_key("empty", credits=0)["key"]
    res = client.get("/v1/jobs", headers={"X-Api-Key": key})
    assert res.status_code == 402
    assert res.json()["error"]["code"] == "out_of_credits"
    stats = client.get("/v1/stats", headers={"X-Api-Key": key})
    assert stats.status_code == 200
    assert stats.headers["x-credits-remaining"] == "0"

    monkeypatch.setattr(settings, "ollama_url", "http://ollama.test")
    monkeypatch.setattr(settings, "llm_base_url", None)

    def fake_post(url, json=None, headers=None, timeout=None):
        return FakeResponse({"message": {"content": '{"results":[{"index":0,"score":80,"reason":"ok"},{"index":1,"score":70,"reason":"ok"}]}'}})

    monkeypatch.setattr("app.service.ai.httpx.post", fake_post)
    res = client.post("/v1/ai/score", json={"records": [{"title": "A"}, {"title": "B"}]})
    assert res.status_code == 200, res.text
    assert res.headers["x-credits-cost"] == "2"
    assert res.headers["x-credits-remaining"] == "498"


def test_invalid_key_is_rejected(client):
    res = client.get("/v1/jobs", headers={"X-Api-Key": "not-a-valid-key"})
    assert res.status_code == 401
    assert res.json()["error"]["code"] == "invalid_key"


def test_account_safety_limits_and_failed_charge_refund(client, monkeypatch):
    seed_jobs()
    accounts = client.get("/v1/accounts").json()["data"]
    assert accounts[0]["account_id"] == "acc_local"
    now = datetime.now(timezone.utc)
    old = (now - timedelta(days=40)).isoformat(timespec="seconds").replace("+00:00", "Z")
    today = now.isoformat(timespec="seconds").replace("+00:00", "Z")
    with db() as conn:
        conn.execute("UPDATE accounts SET created_at = ? WHERE account_id = 'acc_local'", (old,))
        person_id = conn.execute("SELECT person_id FROM linkedin_people LIMIT 1").fetchone()[0]
        for _ in range(125):
            conn.execute(
                "INSERT INTO account_usage (account_id, action, created_at) VALUES (?, ?, ?)",
                ("acc_local", "profile_views", today),
            )
    before = client.get("/v1/stats").headers["x-credits-remaining"]
    limited = client.get(f"/v1/people/{person_id}")
    assert limited.status_code == 429
    assert limited.json()["error"]["code"] == "rate_limited"
    assert limited.headers["x-credits-remaining"] == before
    assert client.get("/v1/stats").headers["x-credits-remaining"] == before

    with db() as conn:
        conn.execute("UPDATE accounts SET status = 'paused' WHERE account_id = 'acc_local'")
    paused = client.get("/v1/people?limit=5")
    assert paused.status_code == 423
    assert paused.json()["error"]["code"] == "account_paused"
    assert paused.headers["x-credits-remaining"] == before

    with db() as conn:
        conn.execute("UPDATE accounts SET status = 'ok' WHERE account_id = 'acc_local'")
    monkeypatch.setattr(settings, "account_working_hours_only", True)
    monkeypatch.setattr(accounts_service, "_now", lambda: datetime(2026, 12, 19, 3, 0, tzinfo=timezone.utc))
    off_hours = client.get("/v1/people?limit=5")
    assert off_hours.status_code == 403
    assert off_hours.json()["error"]["code"] == "outside_working_hours"
    assert off_hours.headers["x-credits-remaining"] == before


def test_dataset_routes(client):
    seed_jobs()
    summary = client.get("/v1/dataset")
    assert summary.status_code == 200
    assert summary.json()["column_count"] == 30
    assert summary.json()["total_jobs"] == 4
    sample = client.get("/v1/dataset/sample?limit=2")
    assert sample.status_code == 200
    assert sample.json()["sample_size"] == 2
    days = client.get("/v1/dataset/days")
    assert days.status_code == 200
    assert days.json()["total"] == len(days.json()["data"])
    exported = client.get("/v1/export/slice?format=csv&country=US")
    assert exported.status_code == 200
    assert "Data Engineer" in exported.text


async def test_mcp_account_flow_and_confirmations(fresh_db):
    seed_jobs()
    mcp = build_mcp()
    async with Client(mcp) as c:
        accounts = (await c.call_tool("list_accounts", {})).data
        assert accounts[0]["account_id"] == "acc_local"
        profile = (await c.call_tool("get_my_profile", {})).data
        assert profile["id"] == "acc_local"
        people = (await c.call_tool("search_people", {"limit": 10})).data
        assert people["total"] > 10
        pid = people["data"][0]["public_id"]
        assert (await c.call_tool("get_person", {"public_id": pid})).data["public_id"] == pid
        await c.call_tool("get_person_posts", {"public_id": pid})

        denied = await c.call_tool(
            "send_invitation", {"person_id": pid}, raise_on_error=False
        )
        assert denied.is_error is True
        assert "confirmation_required" in denied.content[0].text or "confirm=true" in denied.content[0].text

        posts = (await c.call_tool("search_posts", {"limit": 10})).data
        post_id = posts["data"][0]["post_id"]
        await c.call_tool("get_post", {"post_id": post_id})
        await c.call_tool("get_post_reactions", {"post_id": post_id})
        await c.call_tool("react_to_post", {"post_id": post_id, "reaction": "like", "confirm": True})
        await c.call_tool("comment_on_post", {"post_id": post_id, "comment": "hello", "confirm": True})

        convos = (await c.call_tool("list_conversations", {})).data
        convo_id = convos["data"][0]["conversation_id"]
        await c.call_tool("get_conversation", {"conversation_id": convo_id})
        await c.call_tool(
            "send_message",
            {"conversation_id": convo_id, "message": "Checking in", "confirm": True},
        )

        people2 = (await c.call_tool("search_people", {"limit": 10})).data
        target = next(p for p in people2["data"] if p["public_id"] != pid)
        await c.call_tool(
            "send_invitation",
            {"person_id": target["public_id"], "message": "Connect?", "confirm": True},
        )
        await c.call_tool("save_job", {"job_id": 1001, "confirm": True})
        # further account calls after the low limits above use fresh searches, so use list endpoints only
        await c.call_tool("list_invitations", {})
        await c.call_tool("list_connections", {})
        exported = (await c.call_tool(
            "export_slice", {"format": "jsonl", "country": "US"}
        )).data
        assert exported["rows"] >= 1
