from pathlib import Path

import pytest
from fastapi.testclient import TestClient
from fastmcp import Client
from fastmcp.exceptions import ToolError

from app.config import settings
from app.db import db, now_iso
from app.main import create_app
from app.mcp_server import RoledexKeyVerifier, build_mcp
from tests.test_api import seed_jobs

TOOL_NAMES = [
    "search_jobs",
    "get_job",
    "search_companies",
    "get_company",
    "get_stats",
    "ai_score",
    "ai_classify",
    "ai_extract",
    "ai_write",
    "list_leads",
    "save_lead",
    "list_lead_lists",
    "list_watchlists",
    "add_watchlist",
    "export_slice",
    "list_accounts",
    "get_my_profile",
    "search_people",
    "get_person",
    "get_person_posts",
    "search_linkedin_companies",
    "get_company_employees",
    "get_company_posts",
    "follow_company",
    "list_connections",
    "list_invitations",
    "send_invitation",
    "list_conversations",
    "get_conversation",
    "send_message",
    "search_posts",
    "get_post",
    "get_post_reactions",
    "react_to_post",
    "comment_on_post",
    "save_job",
]


class FakeResponse:
    def __init__(self, payload: dict):
        self._payload = payload

    def raise_for_status(self):
        return None

    def json(self):
        return self._payload


@pytest.fixture()
def seeded(fresh_db):
    seed_jobs()


async def test_tools_list_is_stable_and_annotated(fresh_db):
    mcp = build_mcp()
    async with Client(mcp) as client:
        first = await client.list_tools()
        second = await client.list_tools()
    assert [tool.name for tool in first] == TOOL_NAMES
    assert [tool.name for tool in second] == TOOL_NAMES
    by_name = {tool.name: tool for tool in first}
    assert by_name["search_jobs"].annotations.read_only_hint is True
    assert by_name["save_lead"].annotations.read_only_hint is False
    assert by_name["add_watchlist"].annotations.read_only_hint is False
    assert by_name["export_slice"].annotations.read_only_hint is False
    assert by_name["ai_score"].annotations.open_world_hint is True
    assert by_name["list_accounts"].annotations.read_only_hint is True
    assert by_name["send_invitation"].annotations.read_only_hint is False
    assert "full-text" in by_name["search_jobs"].description
    for tool in first:
        assert tool.input_schema["type"] == "object"
        assert tool.description


async def test_search_get_company_and_stats(seeded):
    mcp = build_mcp()
    async with Client(mcp) as client:
        res = await client.call_tool("search_jobs", {"q": "data engineer", "country": "US"})
        assert res.is_error is False
        assert res.data["total"] == 1
        assert res.data["data"][0]["job_id"] == 1001
        assert "description" not in res.data["data"][0]

        res = await client.call_tool("search_jobs", {"skills": ["Python"], "salary": True})
        assert {item["job_id"] for item in res.data["data"]} == {1001}

        res = await client.call_tool("search_jobs", {"seniority": "entry", "sort": "newest"})
        assert {item["job_id"] for item in res.data["data"]} == {1003}

        job = (await client.call_tool("get_job", {"job_id": 1001})).data
        assert job["title"] == "Senior Data Engineer"
        assert job["description"].startswith("Build data pipelines")
        assert job["skills"] == ["Python", "SQL", "Spark"]

        companies = (await client.call_tool("search_companies", {"q": "acme"})).data
        assert companies["total"] == 1
        assert companies["data"][0]["name"] == "Acme Analytics"

        company = (await client.call_tool("get_company", {"company_id": "acme-analytics"})).data
        assert company["company"]["name"] == "Acme Analytics"
        assert company["company"]["open_jobs"] == 1
        assert [item["job_id"] for item in company["jobs"]] == [1001]

        stats = (await client.call_tool("get_stats", {})).data
        assert stats["total_jobs"] == 4
        assert stats["active_jobs"] == 3
        assert stats["companies"] == 2


async def test_missing_records_are_tool_errors(seeded):
    mcp = build_mcp()
    async with Client(mcp) as client:
        with pytest.raises(ToolError):
            await client.call_tool("get_job", {"job_id": 424242})
        res = await client.call_tool("get_job", {"job_id": 424242}, raise_on_error=False)
        assert res.is_error is True
        assert "not found" in res.content[0].text
        res = await client.call_tool("get_company", {"company_id": "nope"}, raise_on_error=False)
        assert res.is_error is True
        alias = (await client.call_tool("get_company", {"identifier": "acme-analytics"})).data
        assert alias["company"]["name"] == "Acme Analytics"


async def test_leads_watchlists_and_export(seeded):
    mcp = build_mcp()
    async with Client(mcp) as client:
        lead = (await client.call_tool(
            "save_lead",
            {"job_id": 1001, "list_name": "shortlist", "note": "first", "confirm": True},
        )).data
        assert lead["job_id"] == 1001
        assert lead["list_name"] == "shortlist"
        assert lead["note"] == "first"
        again = (await client.call_tool(
            "save_lead",
            {"job_id": 1001, "list_name": "shortlist", "note": "updated", "confirm": True},
        )).data
        assert again["id"] == lead["id"]
        assert again["note"] == "updated"

        leads = (await client.call_tool("list_leads", {"list_name": "shortlist"})).data
        assert leads["total"] == 1
        lists = (await client.call_tool("list_lead_lists", {})).data
        assert [(item["name"], item["lead_count"]) for item in lists] == [("shortlist", 1)]

        watchlist = (await client.call_tool(
            "add_watchlist",
            {
                "name": "DE data",
                "keywords": "data engineer",
                "location": "Germany",
                "filters": {"posted": "7d"},
                "confirm": True,
            },
        )).data
        assert watchlist["name"] == "DE data"
        assert watchlist["filters"] == {"posted": "7d"}
        listed = (await client.call_tool("list_watchlists", {})).data
        assert [item["id"] for item in listed] == [watchlist["id"]]

        exported = (await client.call_tool("export_slice", {"format": "parquet"})).data
        assert exported["format"] == "parquet"
        assert exported["rows"] == 4
        assert exported["filename"].endswith(".parquet")
        assert Path(exported["path"]).exists()

        csv_export = (await client.call_tool(
            "export_slice", {"format": "csv", "day": "2026-01-02"}
        )).data
        assert csv_export["filename"] == "jobs-2026-01-02.csv"
        assert Path(csv_export["path"]).exists()

        bad = await client.call_tool("export_slice", {"format": "xml"}, raise_on_error=False)
        assert bad.is_error is True


async def test_ai_tool_uses_configured_model(seeded, monkeypatch):
    monkeypatch.setattr(settings, "ollama_url", "http://ollama.test")
    monkeypatch.setattr(settings, "llm_base_url", None)
    calls: list[dict] = []

    def fake_post(url, json=None, headers=None, timeout=None):
        calls.append(json)
        return FakeResponse(
            {"message": {"content": '{"results":[{"index":0,"score":91,"reason":"fit"}]}'}}
        )

    monkeypatch.setattr("app.service.ai.httpx.post", fake_post)
    mcp = build_mcp()
    async with Client(mcp) as client:
        res = await client.call_tool(
            "ai_score", {"records": [{"title": "Data Engineer"}], "instruction": "fit"}
        )
        assert res.data["results"][0]["score"] == 91
        assert res.data["model"] == "qwen3:8b"
        assert calls[0]["format"] == "json"

        monkeypatch.setattr(settings, "ollama_url", None)
        unconfigured = await client.call_tool(
            "ai_score", {"records": [{"title": "Data Engineer"}]}, raise_on_error=False
        )
        assert unconfigured.is_error is True
        assert "No AI provider configured" in unconfigured.content[0].text


async def test_key_verifier(fresh_db):
    verifier = RoledexKeyVerifier()
    assert await verifier.verify_token("wrong-key") is None
    token = await verifier.verify_token(settings.api_key)
    assert token is not None
    assert token.client_id.startswith("key:key_")
    assert set(token.scopes) == {
        "jobs:read",
        "datasets:read",
        "webhooks:manage",
        "account:write",
    }
    assert token.resource == settings.mcp_audience
    with db() as conn:
        conn.execute(
            "INSERT INTO api_keys (key, name, created_at) VALUES (?, ?, ?)",
            ("extra-key", "test", now_iso()),
        )
    assert await verifier.verify_token("extra-key") is not None


def test_mcp_http_mount_and_ui(fresh_db):
    app = create_app()
    with TestClient(app) as client:
        body = {
            "jsonrpc": "2.0",
            "id": 1,
            "method": "initialize",
            "params": {
                "protocolVersion": "2025-03-26",
                "capabilities": {},
                "clientInfo": {"name": "probe", "version": "1"},
            },
        }
        headers = {
            "Accept": "application/json, text/event-stream",
            "Content-Type": "application/json",
        }
        res = client.post("/mcp/", json=body, headers=headers)
        assert res.status_code == 200
        assert "protocolVersion" in res.text

        index = client.get("/")
        assert index.status_code == 200
        assert "Roledex" in index.text
        assert client.get("/static/app.js").status_code == 200
        assert client.get("/static/app.css").status_code == 200
