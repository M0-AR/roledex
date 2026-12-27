import json
from typing import Any

from fastmcp import FastMCP
from fastmcp.server.auth import AccessToken, RemoteAuthProvider, TokenVerifier
from fastmcp.server.dependencies import get_access_token, get_http_headers
from mcp.types import ToolAnnotations
from pydantic import AnyHttpUrl

from app.api.deps import is_valid_key
from app.config import settings
from app.service import accounts as accounts_service
from app.service import ai as ai_service
from app.service import companies as companies_service
from app.service import credits as credits_service
from app.service import export as export_service
from app.service import jobs as jobs_service
from app.service import keys as keys_service
from app.service import leads as leads_service
from app.service import stats as stats_service
from app.service import watchlists as watchlists_service
from app.service.errors import NotFoundError, ServiceError

READ_ONLY = ToolAnnotations(
    read_only_hint=True, destructive_hint=False, idempotent_hint=True, open_world_hint=False
)
WRITE = ToolAnnotations(
    read_only_hint=False, destructive_hint=False, idempotent_hint=False, open_world_hint=False
)
AI = ToolAnnotations(
    read_only_hint=True, destructive_hint=False, idempotent_hint=True, open_world_hint=True
)
EXPORT = ToolAnnotations(
    read_only_hint=False, destructive_hint=False, idempotent_hint=True, open_world_hint=False
)

INSTRUCTIONS = (
    "Roledex is a local LinkedIn jobs and simulated LinkedIn account workspace. "
    "Job and company data is stored on this machine in SQLite; account-layer people, posts, "
    "connections, invitations, conversations and messages are deterministic simulations kept "
    "in local tables, and no requests leave the machine except AI tools, which call the "
    "configured local or remote model. Jobs and companies cost credits per request, account "
    "reads and writes cost the documented flat credits, AI costs 1 credit per record, and "
    "leads are free. Every write tool requires confirm=true after you have shown the user "
    "exactly what will be sent. Typical flow: search_jobs or get_job, search_companies or "
    "get_company, ai_* for scoring/classification/extraction/drafting, save_lead to keep a "
    "job or company, and list_accounts / get_my_profile / search_people / conversations / "
    "posts tools for the simulated LinkedIn account layer. Safety limits warm up over three "
    "weeks and are enforced per account."
)


def _mcp_key() -> str:
    try:
        headers = get_http_headers() or {}
        lowered = {str(k).lower(): v for k, v in headers.items()}
        raw = lowered.get("authorization") or ""
        token = str(raw).strip()
        if token.lower().startswith("bearer "):
            token = token[7:].strip()
        if token and is_valid_key(token):
            return token
    except Exception:
        pass
    try:
        access = get_access_token()
        if access is not None and getattr(access, "token", None) and is_valid_key(access.token):
            return access.token
    except Exception:
        pass
    return settings.api_key


def _bill(op: str, cost: int | None = None) -> None:
    if not settings.credits_enabled:
        return
    amount = credits_service.CREDIT_COSTS.get(op, 0) if cost is None else int(cost)
    if amount > 0:
        credits_service.charge(_mcp_key(), op, amount)


def _confirm(confirm: bool, action: str) -> None:
    if not confirm:
        raise ServiceError(
            "confirmation_required",
            f"{action} is a LinkedIn account write and requires confirm=true after showing the user what will be sent",
            428,
        )


def _ai_precheck(records: list[dict[str, Any]]) -> None:
    if settings.credits_enabled and records and len(records) <= ai_service.MAX_RECORDS:
        credits_service.ensure_credits(_mcp_key(), len(records))


def _ai_charge(op: str, records: list[dict[str, Any]]) -> None:
    if settings.credits_enabled and records and len(records) <= ai_service.MAX_RECORDS:
        credits_service.charge(_mcp_key(), op, len(records))


TOOL_SCOPES: dict[str, str] = {
    "search_jobs": keys_service.SCOPE_JOBS_READ,
    "get_job": keys_service.SCOPE_JOBS_READ,
    "search_companies": keys_service.SCOPE_JOBS_READ,
    "get_company": keys_service.SCOPE_JOBS_READ,
    "get_stats": keys_service.SCOPE_JOBS_READ,
    "ai_score": keys_service.SCOPE_JOBS_READ,
    "ai_classify": keys_service.SCOPE_JOBS_READ,
    "ai_extract": keys_service.SCOPE_JOBS_READ,
    "ai_write": keys_service.SCOPE_JOBS_READ,
    "list_leads": keys_service.SCOPE_JOBS_READ,
    "save_lead": keys_service.SCOPE_JOBS_READ,
    "list_lead_lists": keys_service.SCOPE_JOBS_READ,
    "list_watchlists": keys_service.SCOPE_JOBS_READ,
    "add_watchlist": keys_service.SCOPE_JOBS_READ,
    "export_slice": keys_service.SCOPE_DATASETS_READ,
}
for _account_tool in (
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
):
    TOOL_SCOPES[_account_tool] = keys_service.SCOPE_ACCOUNT_WRITE


class _RoledexTokenVerifier(TokenVerifier):
    async def verify_token(self, token: str) -> AccessToken | None:
        if not token:
            return None
        row = keys_service.authenticate(token, touch=True, check_audience=True)
        if row is None:
            return None
        return AccessToken(
            token=token,
            client_id=f"key:{row.get('key_id') or row['key']}",
            scopes=keys_service.record_scopes(row),
            expires_at=keys_service.expiry_epoch(row.get("expires_at")),
            resource=settings.mcp_audience,
            claims={
                "key_id": row.get("key_id"),
                "audience": row.get("audience"),
                "name": row.get("name"),
            },
        )


class RoledexKeyVerifier(RemoteAuthProvider):
    def __init__(self):
        super().__init__(
            token_verifier=_RoledexTokenVerifier(),
            authorization_servers=[AnyHttpUrl(settings.mcp_authorization_server_url)],
            base_url=settings.public_base_url,
            resource_base_url=settings.mcp_resource_url,
            scopes_supported=list(keys_service.ALL_SCOPES),
            resource_name=settings.app_name,
            resource_documentation=AnyHttpUrl(f"{settings.public_base_url}/llms.txt"),
        )

    def _get_resource_url(self, path: str | None = None) -> AnyHttpUrl:
        return AnyHttpUrl(settings.mcp_resource_url)


def _header_value(scope: dict[str, Any], name: str) -> str | None:
    for raw_name, raw_value in scope.get("headers", []):
        if raw_name.decode("latin1").lower() == name:
            return raw_value.decode("latin1")
    return None


def _scope_token(scope: dict[str, Any]) -> str | None:
    auth = _header_value(scope, "authorization") or ""
    if auth.lower().startswith("bearer "):
        token = auth[7:].strip()
        if token:
            return token
    return None


def _tool_calls(payload: Any) -> list[tuple[str | None, str | None]]:
    items = payload if isinstance(payload, list) else [payload]
    calls: list[tuple[str | None, str | None]] = []
    for item in items:
        if not isinstance(item, dict) or item.get("method") != "tools/call":
            continue
        params = item.get("params") if isinstance(item.get("params"), dict) else {}
        name = params.get("name") if isinstance(params, dict) else None
        calls.append((name if isinstance(name, str) else None, TOOL_SCOPES.get(name)))
    return calls


async def _send_json(
    send: Any,
    status: int,
    payload: dict[str, Any],
    headers: list[tuple[bytes, bytes]] | None = None,
) -> None:
    body = json.dumps(payload).encode("utf-8")
    response_headers = [
        (b"content-type", b"application/json"),
        (b"content-length", str(len(body)).encode("ascii")),
    ]
    response_headers.extend(headers or [])
    await send({"type": "http.response.start", "status": status, "headers": response_headers})
    await send({"type": "http.response.body", "body": body})


class MCPAuthGuard:
    """Enforce per-key MCP scopes and rate limits with real HTTP status codes."""

    def __init__(self, app: Any):
        self.app = app

    async def __call__(self, scope: dict[str, Any], receive: Any, send: Any) -> None:
        if scope.get("type") != "http":
            await self.app(scope, receive, send)
            return
        token = _scope_token(scope)
        if not token:
            await self.app(scope, receive, send)
            return
        row = keys_service.authenticate(token, touch=False, check_audience=True)
        if row is None:
            if settings.auth_required:
                await self.app(scope, receive, send)
                return
            await _send_json(
                send,
                401,
                {"error": {"code": "invalid_key", "message": "invalid API key"}},
                [
                    (
                        b"www-authenticate",
                        f'Bearer error="invalid_token", resource_metadata="{settings.mcp_resource_metadata_url}"'.encode(),
                    )
                ],
            )
            return
        if scope.get("method") != "POST":
            await self.app(scope, receive, send)
            return
        try:
            keys_service.enforce_rate_limit(token)
        except ServiceError as exc:
            await _send_json(
                send,
                exc.status,
                {"error": {"code": exc.code, "message": exc.message}},
                [(b"retry-after", b"60")],
            )
            return
        messages: list[dict[str, Any]] = []
        chunks: list[bytes] = []
        while True:
            message = await receive()
            messages.append(message)
            if message.get("type") == "http.request":
                chunks.append(message.get("body", b""))
                if not message.get("more_body", False):
                    break
            elif message.get("type") == "http.disconnect":
                break
        body = b"".join(chunks)
        try:
            payload = json.loads(body) if body else {}
        except (json.JSONDecodeError, UnicodeDecodeError):
            payload = {}
        for tool_name, required in _tool_calls(payload):
            if required and not keys_service.has_scope(row, required):
                await _send_json(
                    send,
                    403,
                    {
                        "error": {
                            "code": "insufficient_scope",
                            "message": f"MCP tool {tool_name} requires scope {required}",
                            "required_scope": required,
                        }
                    },
                    [
                        (
                            b"www-authenticate",
                            f'Bearer error="insufficient_scope", scope="{required}", '
                            f'resource_metadata="{settings.mcp_resource_metadata_url}"'.encode(),
                        )
                    ],
                )
                return
        index = 0

        async def replay_receive() -> dict[str, Any]:
            nonlocal index
            if index < len(messages):
                message = messages[index]
                index += 1
                return message
            return await receive()

        await self.app(scope, replay_receive, send)


def build_mcp(auth_required: bool | None = None) -> FastMCP:
    required = settings.auth_required if auth_required is None else auth_required
    mcp = FastMCP(
        name=settings.app_name,
        instructions=INSTRUCTIONS,
        auth=RoledexKeyVerifier() if required else None,
    )

    @mcp.tool(name="search_jobs", annotations=READ_ONLY)
    def search_jobs(
        q: str | None = None,
        company: str | None = None,
        country: str | list[str] | None = None,
        seniority: str | list[str] | None = None,
        employment: str | list[str] | None = None,
        workplace: str | None = None,
        posted: str | None = None,
        salary: bool = False,
        skills: list[str] | str | None = None,
        sort: str = "relevance",
        limit: int = 25,
        page: int | None = None,
        offset: int = 0,
        include_closed: bool = False,
    ) -> dict[str, Any]:
        """Search indexed jobs with full-text q matching title, company, description (1 credit); company matches name or id; country is ISO code(s) or name(s); seniority and employment accept canonical values or aliases; posted is 24h, 3d, 7d, or 30d; salary=true requires known salary; limit 1-50 (default 25); page or offset paginates; include_closed=true also returns closed postings."""
        _bill("search_jobs")
        return jobs_service.search_jobs(
            q=q,
            company=company,
            country=country,
            seniority=seniority,
            employment=employment,
            workplace=workplace,
            posted=posted,
            salary=salary,
            skills=skills,
            sort=sort,
            limit=limit,
            offset=offset,
            page=page,
            include_closed=include_closed,
        )

    @mcp.tool(name="get_job", annotations=READ_ONLY)
    def get_job(job_id: int) -> dict[str, Any]:
        """Fetch one job by LinkedIn job_id (1 credit), including description text, skills, salary, company, and apply URL."""
        _bill("get_job")
        job = jobs_service.get_job(int(job_id))
        if job is None:
            raise NotFoundError("job_not_found", f"job {job_id} not found")
        return job

    @mcp.tool(name="search_companies", annotations=READ_ONLY)
    def search_companies(
        q: str | None = None,
        industry: str | None = None,
        country: str | list[str] | None = None,
        size: int | None = None,
        hiring: bool = False,
        profiled: bool = False,
        limit: int = 25,
        page: int | None = None,
        offset: int = 0,
    ) -> dict[str, Any]:
        """Search indexed companies (1 credit) by name or slug/keywords, industry, HQ country, minimum size, hiring=true (has open jobs), or profiled=true. Returns open job counts, HQ, size and open jobs; default limit 25."""
        _bill("search_companies")
        return companies_service.search_companies(
            q=q,
            industry=industry,
            country=country,
            size=size,
            hiring=hiring,
            profiled=profiled,
            limit=limit,
            offset=offset,
            page=page,
        )

    @mcp.tool(name="get_company", annotations=READ_ONLY)
    def get_company(
        company_id: str | int | None = None,
        identifier: str | int | None = None,
    ) -> dict[str, Any]:
        """Fetch a company by numeric LinkedIn company id, slug, or name together with its indexed jobs (1 credit)."""
        ref = company_id if company_id is not None else identifier
        if ref is None:
            raise ServiceError("validation_error", "company_id is required", 422)
        _bill("get_company")
        company = companies_service.get_company(ref)
        if company is None:
            raise NotFoundError("company_not_found", f"company {ref} not found")
        return company

    @mcp.tool(name="get_stats", annotations=READ_ONLY)
    def get_stats() -> dict[str, Any]:
        """Return local index statistics (free): job totals, new jobs in the last day, coverage by country, top companies and skills, field fill rates, watchlists, and the last collector run."""
        return stats_service.get_stats()

    @mcp.tool(name="ai_score", annotations=AI)
    def ai_score(
        records: list[dict[str, Any]],
        instruction: str | None = None,
        criteria: str | None = None,
    ) -> dict[str, Any]:
        """Score 1-25 job or company references ({type:'job'|'company', id}) or arbitrary records from 0 to 100 (1 credit per record) against criteria/instruction, returning score and reason per record."""
        _ai_precheck(records)
        result = ai_service.ai_score(records, instruction, criteria=criteria)
        _ai_charge("ai_score", records)
        return result

    @mcp.tool(name="ai_classify", annotations=AI)
    def ai_classify(
        records: list[dict[str, Any]],
        instruction: str | None = None,
        categories: list[str] | None = None,
    ) -> dict[str, Any]:
        """Classify 1-25 job/company references or arbitrary records into named categories (1 credit per record), guided by instruction or categories."""
        _ai_precheck(records)
        result = ai_service.ai_classify(records, instruction, categories=categories)
        _ai_charge("ai_classify", records)
        return result

    @mcp.tool(name="ai_extract", annotations=AI)
    def ai_extract(
        records: list[dict[str, Any]],
        instruction: str | None = None,
        fields: list[Any] | None = None,
    ) -> dict[str, Any]:
        """Extract named fields from 1-25 job/company references or arbitrary records (1 credit per record). fields lists names to extract, or use instruction."""
        _ai_precheck(records)
        result = ai_service.ai_extract(records, instruction, fields=fields)
        _ai_charge("ai_extract", records)
        return result

    @mcp.tool(name="ai_write", annotations=AI)
    def ai_write(
        records: list[dict[str, Any]],
        instruction: str | None = None,
        criteria: str | None = None,
    ) -> dict[str, Any]:
        """Draft a short text per call from 1-25 job/company references or arbitrary records (1 credit per record), such as an outreach opener or summary."""
        _ai_precheck(records)
        result = ai_service.ai_write(records, instruction, criteria=criteria)
        _ai_charge("ai_write", records)
        return result

    @mcp.tool(name="list_leads", annotations=READ_ONLY)
    def list_leads(
        list_id: int | None = None,
        list_name: str | None = None,
        list: str | None = None,
        type: str | None = None,
        limit: int = 50,
        offset: int = 0,
    ) -> dict[str, Any]:
        """List saved leads (free), optionally filtered by list_id, list_name, list, or type (job, company, person, post). Each lead includes title, subtitle, target id, note, list, and created time."""
        return leads_service.list_leads(
            list_id=list_id, list_name=list_name or list, limit=limit, offset=offset, lead_type=type
        )

    @mcp.tool(name="save_lead", annotations=WRITE)
    def save_lead(
        job_id: int | None = None,
        company_id: int | str | None = None,
        type: str | None = None,
        id: int | str | None = None,
        list_id: int | None = None,
        list_name: str | None = None,
        list: str | None = None,
        note: str | None = None,
        title: str | None = None,
        subtitle: str | None = None,
        url: str | None = None,
        confirm: bool = False,
    ) -> dict[str, Any]:
        """Save a job or company as a lead (free). Requires confirm=true. Provide job_id for a job, or type='company' with id/company_id; list_name/list creates a list if needed (default 'default'). Updating an existing lead updates its note."""
        _confirm(confirm, "save_lead")
        kind = type
        target: Any = id
        if target is None:
            target = company_id if company_id is not None else job_id
        if kind is None and company_id is not None and job_id is None:
            kind = "company"
        if kind is None and job_id is not None:
            kind = "job"
        return leads_service.save_lead(
            job_id=job_id,
            list_id=list_id,
            list_name=list_name or list,
            note=note,
            lead_type=kind,
            target_id=target,
            title=title,
            subtitle=subtitle,
            url=url,
        )

    @mcp.tool(name="list_lead_lists", annotations=READ_ONLY)
    def list_lead_lists() -> list[dict[str, Any]]:
        """List all lead lists with their ids, names, lead counts, and creation times (free)."""
        return leads_service.list_lead_lists()

    @mcp.tool(name="list_watchlists", annotations=READ_ONLY)
    def list_watchlists() -> list[dict[str, Any]]:
        """List configured collection watchlists with keywords, location, filters, active flag, last run time, and status (free)."""
        return watchlists_service.list_watchlists()

    @mcp.tool(name="add_watchlist", annotations=WRITE)
    def add_watchlist(
        name: str,
        keywords: str,
        location: str = "Worldwide",
        geo_id: str | None = None,
        filters: dict[str, Any] | None = None,
        active: bool = True,
        confirm: bool = False,
    ) -> dict[str, Any]:
        """Create a collection watchlist (free, requires confirm=true). keywords is the search query; location defaults to Worldwide; filters may include posted, employment, workplace, easy_apply, and country."""
        _confirm(confirm, "add_watchlist")
        return watchlists_service.add_watchlist(
            name=name,
            keywords=keywords,
            location=location,
            geo_id=geo_id,
            filters=filters,
            active=active,
        )

    @mcp.tool(name="export_slice", annotations=EXPORT)
    def export_slice(
        format: str = "parquet",
        day: str | None = None,
        country: str | None = None,
        industry: str | None = None,
        role: str | None = None,
        company: str | None = None,
        date_from: str | None = None,
        date_to: str | None = None,
        include_provenance: bool = False,
    ) -> dict[str, Any]:
        """Export the job table as a local parquet, jsonl, or csv file (free). day defaults to today's YYYY-MM-DD; optional country, industry, role, company, date_from and date_to filters create a subset. include_provenance=true adds opt-in provenance columns after the canonical 30. Returns path, filename, media type, rows."""
        if any(value is not None for value in (country, industry, role, company, date_from, date_to)):
            result = export_service.build_slice(
                fmt=format,
                country=country,
                industry=industry,
                role=role,
                company=company,
                date_from=date_from,
                date_to=date_to,
                day=day,
                include_provenance=include_provenance,
            )
        else:
            result = export_service.export_slice(
                fmt=format, day=day, include_provenance=include_provenance
            )
        return {
            "format": result["format"],
            "day": result.get("day"),
            "path": result["path"],
            "filename": result["filename"],
            "media_type": result["media_type"],
            "rows": result["rows"],
            "columns": result.get("columns"),
        }

    @mcp.tool(name="list_accounts", annotations=READ_ONLY)
    def list_accounts() -> list[dict[str, Any]]:
        """List connected (simulated) LinkedIn accounts with status and remaining daily and weekly safety limits (free)."""
        return accounts_service.list_accounts(_mcp_key())

    @mcp.tool(name="get_my_profile", annotations=READ_ONLY)
    def get_my_profile(account_id: str | None = None) -> dict[str, Any]:
        """Get the connected (simulated) account's own LinkedIn profile (1 credit)."""
        _bill("get_my_profile")
        return accounts_service.get_my_profile(_mcp_key(), account_id=account_id)

    @mcp.tool(name="search_people", annotations=READ_ONLY)
    def search_people(
        q: str | None = None,
        page: int = 1,
        limit: int = 10,
        account_id: str | None = None,
    ) -> dict[str, Any]:
        """Search LinkedIn people by keywords in a simulated directory (5 credits; 10 per page). Results show id, name, headline, location, company."""
        _bill("search_people")
        return accounts_service.search_people(
            _mcp_key(), q=q, page=page, limit=limit, account_id=account_id
        )

    @mcp.tool(name="get_person", annotations=READ_ONLY)
    def get_person(public_id: str, account_id: str | None = None) -> dict[str, Any]:
        """Get one person's simulated LinkedIn profile (5 credits): headline, experience, education, skills, about."""
        _bill("get_person")
        return accounts_service.get_person(_mcp_key(), public_id, account_id=account_id)

    @mcp.tool(name="get_person_posts", annotations=READ_ONLY)
    def get_person_posts(
        public_id: str,
        page: int = 1,
        limit: int = 10,
        account_id: str | None = None,
    ) -> dict[str, Any]:
        """Get a person's recent simulated LinkedIn posts (3 credits)."""
        _bill("get_person_posts")
        return accounts_service.get_person_posts(
            _mcp_key(), public_id, page=page, limit=limit, account_id=account_id
        )

    @mcp.tool(name="search_linkedin_companies", annotations=READ_ONLY)
    def search_linkedin_companies(
        q: str | None = None,
        page: int = 1,
        limit: int = 10,
        account_id: str | None = None,
    ) -> dict[str, Any]:
        """Search all simulated LinkedIn companies by keywords, including ones that never posted jobs (5 credits; 10 per page)."""
        _bill("search_linkedin_companies")
        return accounts_service.search_linkedin_companies(
            _mcp_key(), q=q, page=page, limit=limit, account_id=account_id
        )

    @mcp.tool(name="get_company_employees", annotations=READ_ONLY)
    def get_company_employees(
        company_id: str | int,
        page: int = 1,
        limit: int = 25,
        account_id: str | None = None,
    ) -> dict[str, Any]:
        """List people who work at a company by its LinkedIn company id (5 credits)."""
        _bill("get_company_employees")
        return accounts_service.get_company_employees(
            _mcp_key(), company_id, page=page, limit=limit, account_id=account_id
        )

    @mcp.tool(name="get_company_posts", annotations=READ_ONLY)
    def get_company_posts(
        company_id: str | int,
        page: int = 1,
        limit: int = 10,
        account_id: str | None = None,
    ) -> dict[str, Any]:
        """Get a company's recent simulated LinkedIn posts (3 credits)."""
        _bill("get_company_posts")
        return accounts_service.get_company_posts(
            _mcp_key(), company_id, page=page, limit=limit, account_id=account_id
        )

    @mcp.tool(name="follow_company", annotations=WRITE)
    def follow_company(
        company_id: str | int,
        confirm: bool = False,
        account_id: str | None = None,
    ) -> dict[str, Any]:
        """Follow a company on the simulated LinkedIn account (2 credits). Requires confirm=true."""
        _confirm(confirm, "follow_company")
        _bill("follow_company")
        return accounts_service.follow_company(
            _mcp_key(), company_id, account_id=account_id
        )

    @mcp.tool(name="list_connections", annotations=READ_ONLY)
    def list_connections(
        page: int = 1,
        limit: int = 25,
        account_id: str | None = None,
    ) -> dict[str, Any]:
        """List the simulated account's connections, newest first (1 credit)."""
        _bill("list_connections")
        return accounts_service.list_connections(
            _mcp_key(), page=page, limit=limit, account_id=account_id
        )

    @mcp.tool(name="list_invitations", annotations=READ_ONLY)
    def list_invitations(
        direction: str | None = None,
        page: int = 1,
        limit: int = 25,
        account_id: str | None = None,
    ) -> dict[str, Any]:
        """List pending sent and received simulated invitations (1 credit); direction may be sent or received."""
        _bill("list_invitations")
        return accounts_service.list_invitations(
            _mcp_key(), direction=direction, page=page, limit=limit, account_id=account_id
        )

    @mcp.tool(name="send_invitation", annotations=WRITE)
    def send_invitation(
        person_id: str | None = None,
        public_id: str | None = None,
        message: str | None = None,
        confirm: bool = False,
        account_id: str | None = None,
    ) -> dict[str, Any]:
        """Send a connection request to a simulated LinkedIn person (10 credits). Requires confirm=true. person_id or public_id is required."""
        _confirm(confirm, "send_invitation")
        pid = person_id or public_id
        if not pid:
            raise ServiceError("validation_error", "person_id is required", 422)
        _bill("send_invitation")
        return accounts_service.send_invitation(
            _mcp_key(), person_id=pid, message=message, account_id=account_id
        )

    @mcp.tool(name="list_conversations", annotations=READ_ONLY)
    def list_conversations(
        page: int = 1,
        limit: int = 25,
        account_id: str | None = None,
    ) -> dict[str, Any]:
        """List the simulated account's inbox conversations, newest first, with unread counts (1 credit)."""
        _bill("list_conversations")
        return accounts_service.list_conversations(
            _mcp_key(), page=page, limit=limit, account_id=account_id
        )

    @mcp.tool(name="get_conversation", annotations=READ_ONLY)
    def get_conversation(
        conversation_id: str | int,
        account_id: str | None = None,
    ) -> dict[str, Any]:
        """Get the messages in one simulated conversation (1 credit)."""
        _bill("get_conversation")
        return accounts_service.get_conversation(
            _mcp_key(), conversation_id, account_id=account_id
        )

    @mcp.tool(name="send_message", annotations=WRITE)
    def send_message(
        person_id: str | None = None,
        public_id: str | None = None,
        recipient_id: str | None = None,
        conversation_id: str | int | None = None,
        message: str | None = None,
        text: str | None = None,
        confirm: bool = False,
        account_id: str | None = None,
    ) -> dict[str, Any]:
        """Message one of the simulated account's connections (3 credits). Requires confirm=true. Provide person_id/public_id/recipient_id or conversation_id, plus message or text."""
        _confirm(confirm, "send_message")
        pid = person_id or public_id or recipient_id
        body_text = message or text
        if not body_text:
            raise ServiceError("validation_error", "message is required", 422)
        if not pid and conversation_id is None:
            raise ServiceError("validation_error", "person_id or conversation_id is required", 422)
        _bill("send_message")
        return accounts_service.send_message(
            _mcp_key(),
            person_id=pid,
            message=body_text,
            conversation_id=conversation_id,
            account_id=account_id,
        )

    @mcp.tool(name="search_posts", annotations=READ_ONLY)
    def search_posts(
        q: str | None = None,
        posted: str | None = None,
        sort: str = "latest",
        from_public_id: str | None = None,
        from_id: str | None = None,
        page: int = 1,
        limit: int = 10,
        account_id: str | None = None,
    ) -> dict[str, Any]:
        """Search simulated LinkedIn posts by keywords (5 credits; 10 per page). posted is 24h, week, or month; sort is top or latest; from_public_id/from_id filters one person's posts."""
        _bill("search_posts")
        return accounts_service.search_posts(
            _mcp_key(),
            q=q,
            posted=posted,
            sort=sort,
            from_person_id=from_public_id or from_id,
            page=page,
            limit=limit,
            account_id=account_id,
        )

    @mcp.tool(name="get_post", annotations=READ_ONLY)
    def get_post(post_id: str) -> dict[str, Any]:
        """Get one simulated LinkedIn post with counts by activity id (1 credit)."""
        _bill("get_post")
        return accounts_service.get_post(_mcp_key(), post_id)

    @mcp.tool(name="get_post_reactions", annotations=READ_ONLY)
    def get_post_reactions(
        post_id: str,
        account_id: str | None = None,
    ) -> dict[str, Any]:
        """List who reacted to a simulated post (3 credits)."""
        _bill("get_post_reactions")
        return accounts_service.get_post_reactions(
            _mcp_key(), post_id, account_id=account_id
        )

    @mcp.tool(name="react_to_post", annotations=WRITE)
    def react_to_post(
        post_id: str,
        reaction: str = "like",
        type: str | None = None,
        confirm: bool = False,
        account_id: str | None = None,
    ) -> dict[str, Any]:
        """React to a simulated post with like, celebrate, support, love, insightful, or funny (2 credits). Requires confirm=true."""
        _confirm(confirm, "react_to_post")
        kind = type or reaction or "like"
        if kind.strip().lower() not in accounts_service.REACTION_TYPES:
            raise ServiceError(
                "validation_error",
                f"reaction must be one of {', '.join(sorted(accounts_service.REACTION_TYPES))}",
                422,
            )
        _bill("react_to_post")
        return accounts_service.react_to_post(
            _mcp_key(), post_id, reaction=kind, account_id=account_id
        )

    @mcp.tool(name="comment_on_post", annotations=WRITE)
    def comment_on_post(
        post_id: str,
        comment: str | None = None,
        text: str | None = None,
        confirm: bool = False,
        account_id: str | None = None,
    ) -> dict[str, Any]:
        """Comment on a simulated post (5 credits). Requires confirm=true. comment or text is required."""
        _confirm(confirm, "comment_on_post")
        body_text = (comment or text or "").strip()
        if not body_text:
            raise ServiceError("validation_error", "comment is required", 422)
        _bill("comment_on_post")
        return accounts_service.comment_on_post(
            _mcp_key(), post_id, body_text, account_id=account_id
        )

    @mcp.tool(name="save_job", annotations=WRITE)
    def save_job(
        job_id: int | str,
        confirm: bool = False,
        account_id: str | None = None,
    ) -> dict[str, Any]:
        """Save a job to the simulated account's LinkedIn saved jobs (1 credit). Requires confirm=true."""
        _confirm(confirm, "save_job")
        _bill("save_job")
        return accounts_service.save_job(
            _mcp_key(), job_id, account_id=account_id
        )

    return mcp


mcp = build_mcp()
mcp_http_app = mcp.http_app(path="/", stateless_http=True)
