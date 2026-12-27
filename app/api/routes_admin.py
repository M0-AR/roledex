from fastapi import APIRouter, Body, Depends, Query, Request
from fastapi.responses import FileResponse, JSONResponse, PlainTextResponse

from app.api.deps import effective_key, require_operator, require_scope
from app.config import settings
from app.db import db, now_iso
from app.models import (
    DeletionIn,
    KeyCreateIn,
    RetentionRunIn,
    WatchlistIn,
    WatchlistOut,
    WebhookIn,
    WebhookRotateSecretIn,
)
from app.service import ai as ai_service
from app.service import credits as credits_service
from app.service import export as export_service
from app.service import keys as keys_service
from app.service import quality as quality_service
from app.service import retention as retention_service
from app.service import stats as stats_service
from app.service import status as status_service
from app.service import watchlists as watchlists_service
from app.service import webhooks as webhook_service

VERSION = "0.2.0"

LLMS_TXT = """# Roledex

Roledex is a local-first jobs index and simulated LinkedIn account workspace: collector, REST API, MCP server, Parquet/CSV/JSONL exports and a one-page UI on one machine.
Base URL: http://127.0.0.1:8000
Auth: disabled by default (`api_key=lf_local`). REST accepts `Authorization: Bearer <key>` or `X-Api-Key: <key>`; MCP accepts only `Authorization: Bearer <key>`; keys are never accepted in query strings. Valid keys are the configured operator key plus rows in `api_keys`.
API keys (operator only): POST /v1/keys, GET /v1/keys (masked), POST /v1/keys/{key_id}/rotate, POST /v1/keys/{key_id}/revoke. Scopes: jobs:read, datasets:read, webhooks:manage, account:write (omitted scopes = all; [] = none). Optional expires_at, rate_limit_per_minute, daily_credit_limit, monthly_credit_limit and audience. Invalid/revoked/expired keys return 401 `invalid_key`; missing credentials with auth required return 401 `unauthorized`.
Credits: free local credits are created lazily per key. Responses include `x-credits-remaining`; exhausted keys get HTTP 402 `out_of_credits`. Over-limit requests get 429 `rate_limited` or `quota_exceeded`. Set `ROLEDEX_CREDITS_ENABLED=false` to disable charging.
Errors: {"error": {"code": "...", "message": "..."}}

## Credits (per request unless noted)
- Jobs: search 1, get 1. Companies: search 1, get 1.
- AI score/classify/extract/write: 1 credit per record (1-25 records); prechecked before the model call.
- Leads, lead lists, watchlists, stats, quality, runs, dataset, exports, usage, webhooks, status and data-policy: free.
- Account read: list accounts free; me 1; people search 5, person 5, person posts 3; LinkedIn companies 5, employees 5, company posts 3; follow 2; connections 1; invitations 1, send invitation 10; conversations 1, conversation 1, send message 3; posts search 5, post 1, post reactions 3, react 2, comment 5; save job 1.

## REST: index and AI
- GET /v1/jobs?q=&company=&country=&seniority=&employment=&workplace=&posted=24h|3d|7d|30d&salary=1&skills=python,sql&sort=relevance|newest&limit=25&offset=0&page=1&include_closed=0
  Array filters are repeatable (`country=US&country=GB`). Results use canonical fields (`id`, `url`, `company`, `salary`, `posted_at_precision`, `source`, ...).
- GET /v1/jobs/{job_id} (1 credit; includes provenance: source_endpoint, source_kind, extraction_method, confidence, first/last_observed_at, detail_source/endpoint/extraction_method, detail_confidence, detail_observed_at; legacy rows derive fallback with derived=true)
- GET /v1/jobs/{job_id}/events?limit=50&offset=0 (job change history; free)
- GET /v1/changes?cursor=0&since=ISO&event=job.created|job.updated|job.closed|job.reopened|job.recovered&category=job|lifecycle|update|created|updated|closed|reopened|recovered|all&job_id=&company=&limit=50&offset=0 (global change feed; cursor pagination plus retention metadata; free)
- GET /v1/companies?q=&industry=&country=&size=&hiring=1&profiled=1&limit=25&offset=0|page=1
- GET /v1/companies/{company_id} (company id, slug or name)
- GET /v1/leads?type=job|company|person|post&list=&list_name=&list_id=&limit=50&offset=0
- POST /v1/leads body: {"type":"job|company|person|post","id":...,"job_id":...,"company_id":...,"list_name":"default","note":"..."}
- GET|POST /v1/lead-lists
- POST /v1/ai/score|classify|extract|write body: {"records":[{"type":"job","id":1001} or {...}],"instruction":"...","criteria":"...","categories":[...],"fields":[...]}

## REST: simulated LinkedIn account layer
No LinkedIn login or network request is made by these endpoints. People, companies, posts, connections, invitations, conversations and messages are deterministic local simulations stored in SQLite. Writes require real side effects only locally.
- GET /v1/accounts (free)
- GET /v1/accounts/{account_id}/me (1)
- GET /v1/people?q=&page=1&limit=10 (5)
- GET /v1/people/{public_id} (5)
- GET /v1/people/{public_id}/posts (3)
- GET /v1/linkedin/companies?q=&page=1&limit=10 (5)
- GET /v1/companies/{company_id}/employees (5)
- GET /v1/companies/{company_id}/posts (3)
- POST /v1/companies/{company_id}/follow (2)
- GET /v1/connections (1)
- GET /v1/invitations?direction=sent|received (1)
- POST /v1/invitations body: {"person_id":...,"public_id":...,"message":"..."} (10)
- GET /v1/conversations (1)
- GET /v1/conversations/{conversation_id} (1)
- POST /v1/messages body: {"person_id":...,"conversation_id":...,"message":"..."} (3)
- GET /v1/posts?q=&posted=24h|week|month&sort=top|latest&from=&page=1&limit=10 (5)
- GET /v1/posts/{post_id} (1)
- GET /v1/posts/{post_id}/reactions (3)
- POST /v1/posts/{post_id}/reactions body: {"reaction":"like|celebrate|support|love|insightful|funny"} (2)
- POST /v1/posts/{post_id}/comments body: {"comment":"...","text":"..."} (5)
- POST /v1/jobs/{job_id}/save (1)

Account safety limits use a three-week warm-up factor (.25/.5/.75/1.0) and enforce daily/weekly caps for profile views, people searches, connection requests, messages and posts. Paused accounts return 423 `account_paused`; capped actions return 429 `rate_limited`. `ROLEDEX_ACCOUNT_WORKING_HOURS_ONLY=true` restricts actions to 08:00-20:00 UTC.

## REST: operations, dataset and exports
- GET /v1/stats | GET /v1/quality?history_limit=30 (returns latest/history snapshots with sample_size and methodology per-field fill definitions) | GET /v1/runs?limit=20 | GET /v1/usage?limit=50
- GET /v1/webhooks | POST /v1/webhooks | DELETE /v1/webhooks/{id} | POST /v1/webhooks/{id}/test | POST /v1/webhooks/{id}/rotate-secret | GET /v1/webhooks/{id}/deliveries | POST /v1/webhooks/{id}/deliveries/{delivery_id}/replay
- GET /status | GET /v1/status | GET /v1/data-policy
- GET|POST /v1/watchlists | GET|PATCH|DELETE /v1/watchlists/{id} | POST /v1/watchlists/{id}/run?limit=20
- GET /v1/export?format=parquet|csv|jsonl&day=YYYY-MM-DD&include_provenance=false (daily cohort file)
- GET /v1/export/slice?format=&country=&industry=&role=&company=&date_from=&date_to=&day=&include_provenance=false (filtered file)
- GET /v1/dataset (summary, 30 columns, exports) | GET /v1/dataset/days | GET /v1/dataset/sample?limit=1000
- Operator only: GET /v1/retention (configured cutoffs + last run); POST /v1/retention/run (apply cutoffs now, audited); GET /v1/deletions?limit=50&offset=0 (audit history); POST|DELETE /v1/deletions (body/query date_from, date_to inclusive YYYY-MM-DD, optional actor; deletes jobs whose first_seen_at is in range, dependent provenance/events/leads/saved rows, matching webhook deliveries/outbox and records/files dated in range; audited as delete_range)
- GET /health | GET /metrics | GET /llms.txt

Dataset files live under `data/days/day=YYYY-MM-DD/` (`jobs.parquet`, `jobs.csv`, `jobs.jsonl`, `manifest.json`); manifests finalize at day D+3 00:00 UTC. The canonical export is 30 columns; `include_provenance=true` appends 11 opt-in provenance columns (`source_kind`, `source_endpoint`, `extraction_method`, `confidence`, `first_observed_at`, `last_observed_at`, `detail_source`, `detail_endpoint`, `detail_extraction_method`, `detail_confidence`, `detail_observed_at`) and records `includes_provenance` in the manifest without changing the default contract.

## Provenance, quality, retention and deletion
Provenance confidence: 0.95 JSON-LD detail, 0.8 HTML detail, 0.75 view fallback, 0.5 card-only, 0.7 other. Legacy/seeded jobs without a `job_provenance` row get a derived fallback from row metadata. `GET /v1/quality` rates cover only jobs in the local index (sample_size = total_jobs) and document per-field definitions/predicates in `methodology`; they are not external market coverage or quality claims. Retention settings `ROLEDEX_JOB_RETENTION_DAYS`, `ROLEDEX_JOB_EVENT_RETENTION_DAYS`, `ROLEDEX_WEBHOOK_DELIVERY_RETENTION_DAYS`, `ROLEDEX_EXPORT_RETENTION_DAYS` and `ROLEDEX_RETENTION_INTERVAL_MINUTES` default to disabled (0 days, 360 min). The scheduler runs retention every interval; pending outbox rows are never dropped by age. CLI: `roledex retention [--actor NAME]`, `roledex delete --from YYYY-MM-DD --to YYYY-MM-DD [--actor NAME]`, `roledex export-day --include-provenance`. Every range deletion and retention run is recorded in `deletion_audit` and readable from `GET /v1/deletions`.

## Job events and webhooks
Every collected job records auditable change events (`job.created`, `job.updated`, `job.closed`, `job.reopened`, `job.recovered`) with observed timestamps and field-level `changed` objects. `GET /v1/changes` supports stable event-id cursor pagination (`cursor` exclusive, ascending), `since`, `event`, `category`, `job_id`, `company`, `limit`/`offset` and returns `next_cursor`, `has_more` and `retention` metadata (`oldest_event_id`, `newest_event_id`, `cursor_before_retention`, `cursor_expired`, policy/days). Webhook endpoints subscribe to `*` or any subset of `job.created`, `job.updated`, `job.closed`, `job.reopened`, `job.recovered`, `watchlist.run.completed`, `dataset.finalized`. `POST /v1/webhooks` returns the signing secret once; list endpoints mask it. `POST /v1/webhooks/{id}/rotate-secret` supports optional `secret` and `overlap_seconds`; during overlap deliveries are signed with two `v1=` values (previous and current). Deliveries carry `X-Roledex-Event`, `X-Roledex-Delivery`, `X-Roledex-Event-Id`, `X-Roledex-Idempotency-Key`/`Idempotency-Key`, `X-Roledex-Signature-Version` and `X-Roledex-Signature: t=<unix>,v1=<hex hmac-sha256(secret, '<t>.'+body)>`; responses are capped by `ROLEDEX_WEBHOOK_MAX_RESPONSE_BYTES` and failures are classified (`timeout`, `transport_error`, `retryable_http`, `http_error`, `response_too_large`, `unexpected_error`). Retries are bounded by `ROLEDEX_WEBHOOK_MAX_ATTEMPTS` and `ROLEDEX_WEBHOOK_BACKOFF_SECONDS`. `POST /v1/webhooks/{id}/deliveries/{delivery_id}/replay` replays the stored payload without changing the event ID. Dispatch uses a transactional `webhook_outbox` drained after commit so job events, watchlist runs and finalized datasets dispatch once.

## MCP
Streamable HTTP endpoint: /mcp (Authorization: Bearer <key> only; no query-string keys). Protected-resource metadata: /.well-known/oauth-protected-resource/mcp and /.well-known/oauth-protected-resource. With auth required: missing credentials 401 with WWW-Authenticate resource_metadata; invalid/expired/wrong-audience keys 401 invalid_token; missing tool scope 403 insufficient_scope with required scope in WWW-Authenticate. Keys must match ROLEDEX_MCP_AUDIENCE unless audience is unset.
36 tools: search_jobs, get_job, search_companies, get_company, get_stats, ai_score, ai_classify, ai_extract, ai_write,
list_leads, save_lead, list_lead_lists, list_watchlists, add_watchlist, export_slice,
list_accounts, get_my_profile, search_people, get_person, get_person_posts, search_linkedin_companies,
get_company_employees, get_company_posts, follow_company, list_connections, list_invitations, send_invitation,
list_conversations, get_conversation, send_message, search_posts, get_post, get_post_reactions, react_to_post,
comment_on_post, save_job.
`export_slice` accepts `include_provenance=true` and returns the resulting `columns` plus file metadata. Write tools (`save_lead`, `add_watchlist`, and account writes) require both their scope and `confirm=true` after showing the user what will be sent; otherwise they return `confirmation_required` (HTTP 428 / MCP tool error).
"""

public_router = APIRouter(tags=["system"])
router = APIRouter(prefix="/v1", tags=["admin"])

JOBS_READ = [Depends(require_scope(keys_service.SCOPE_JOBS_READ))]
DATASETS_READ = [Depends(require_scope(keys_service.SCOPE_DATASETS_READ))]
WEBHOOKS_MANAGE = [Depends(require_scope(keys_service.SCOPE_WEBHOOKS_MANAGE))]
OPERATOR_ONLY = [Depends(require_operator)]


@public_router.get(
    "/.well-known/oauth-protected-resource/mcp",
    operation_id="get_mcp_resource_metadata",
)
def mcp_resource_metadata():
    return keys_service.protected_resource_metadata()


@public_router.get(
    "/.well-known/oauth-protected-resource",
    operation_id="get_mcp_resource_metadata_root",
)
def mcp_resource_metadata_root():
    return keys_service.protected_resource_metadata()


@public_router.get("/health")
def health():
    with db() as conn:
        jobs = conn.execute("SELECT COUNT(*) FROM jobs").fetchone()[0]
    return {
        "status": "ok",
        "name": settings.app_name,
        "version": VERSION,
        "db": "ok",
        "jobs": jobs,
        "time": now_iso(),
    }


@public_router.get("/metrics")
def metrics():
    with db() as conn:
        jobs_total = conn.execute("SELECT COUNT(*) FROM jobs").fetchone()[0]
        jobs_active = conn.execute("SELECT COUNT(*) FROM jobs WHERE closed_at IS NULL").fetchone()[0]
        companies = conn.execute("SELECT COUNT(*) FROM companies").fetchone()[0]
        runs = conn.execute("SELECT COUNT(*) FROM collector_runs").fetchone()[0]
        last = conn.execute("SELECT finished_at FROM collector_runs ORDER BY id DESC LIMIT 1").fetchone()
    return {
        "jobs_total": jobs_total,
        "jobs_active": jobs_active,
        "companies": companies,
        "runs": runs,
        "last_run_finished_at": last["finished_at"] if last else None,
        "ai_configured": ai_service.ai_configured(),
    }


@public_router.get("/status", operation_id="get_status")
def status():
    return status_service.get_status()


@public_router.get("/v1/status", operation_id="get_v1_status")
def v1_status():
    return status_service.get_status()


@public_router.get("/v1/data-policy", operation_id="get_data_policy")
def data_policy():
    return status_service.get_data_policy()


@public_router.get("/llms.txt", response_class=PlainTextResponse)
def llms_txt():
    return LLMS_TXT


@router.get("/stats", dependencies=JOBS_READ)
def stats():
    return stats_service.get_stats()


@router.get("/quality", dependencies=JOBS_READ)
def quality(history_limit: int = Query(30, ge=1, le=90)):
    return quality_service.get_quality(history_limit)


@router.get("/retention", operation_id="get_retention", dependencies=OPERATOR_ONLY)
def get_retention():
    return retention_service.get_retention_status()


@router.post("/retention/run", operation_id="run_retention", dependencies=OPERATOR_ONLY)
def run_retention(body: RetentionRunIn | None = None):
    return retention_service.apply_retention(
        actor=(body.actor if body and body.actor else "operator")
    )


@router.get("/deletions", operation_id="list_deletions", dependencies=OPERATOR_ONLY)
def list_deletions(
    limit: int = Query(50, ge=1, le=200),
    offset: int = Query(0, ge=0),
):
    return retention_service.list_deletions(limit=limit, offset=offset)


@router.post("/deletions", operation_id="delete_data_range", dependencies=OPERATOR_ONLY)
def delete_data_range(
    body: DeletionIn | None = None,
    date_from: str | None = Query(None),
    date_to: str | None = Query(None),
    actor: str | None = Query(None),
):
    return retention_service.delete_range(
        body.date_from if body and body.date_from is not None else date_from,
        body.date_to if body and body.date_to is not None else date_to,
        actor=(body.actor if body and body.actor is not None else actor) or "operator",
    )


@router.delete("/deletions", operation_id="delete_data_range_delete", dependencies=OPERATOR_ONLY)
def delete_data_range_delete(
    body: DeletionIn | None = None,
    date_from: str | None = Query(None),
    date_to: str | None = Query(None),
    actor: str | None = Query(None),
):
    return retention_service.delete_range(
        body.date_from if body and body.date_from is not None else date_from,
        body.date_to if body and body.date_to is not None else date_to,
        actor=(body.actor if body and body.actor is not None else actor) or "operator",
    )


@router.get("/watchlists", dependencies=JOBS_READ)
def list_watchlists():
    return {"data": watchlists_service.list_watchlists()}


@router.post("/watchlists", status_code=201, response_model=WatchlistOut, dependencies=JOBS_READ)
def add_watchlist(body: WatchlistIn):
    return watchlists_service.add_watchlist(
        name=body.name,
        keywords=body.keywords,
        location=body.location,
        geo_id=body.geo_id,
        filters=body.filters,
        active=body.active,
    )


@router.get("/watchlists/{watchlist_id}", response_model=WatchlistOut, dependencies=JOBS_READ)
def get_watchlist(watchlist_id: int):
    return watchlists_service.get_watchlist(watchlist_id)


@router.patch("/watchlists/{watchlist_id}", response_model=WatchlistOut, dependencies=JOBS_READ)
def patch_watchlist(watchlist_id: int, active: bool = Body(embed=True)):
    return watchlists_service.set_watchlist_active(watchlist_id, active)


@router.delete("/watchlists/{watchlist_id}", dependencies=JOBS_READ)
def delete_watchlist(watchlist_id: int):
    watchlists_service.delete_watchlist(watchlist_id)
    return {"deleted": True, "id": watchlist_id}


@router.post("/watchlists/{watchlist_id}/run", dependencies=JOBS_READ)
def run_watchlist(watchlist_id: int, limit: int | None = Query(None, ge=1, le=25)):
    return watchlists_service.run_watchlist_by_id(watchlist_id, limit_override=limit)


@router.get("/runs", dependencies=JOBS_READ)
def list_runs(limit: int = Query(20, ge=1, le=100)):
    return {"data": stats_service.list_runs(limit)}


@router.get("/usage", operation_id="get_usage", dependencies=JOBS_READ)
def usage(request: Request, limit: int = Query(50, ge=1, le=200)):
    return credits_service.usage(effective_key(request), limit=limit)


@router.post("/keys", status_code=201, operation_id="create_key", dependencies=OPERATOR_ONLY)
def create_key(body: KeyCreateIn):
    return keys_service.create_key(
        body.name,
        credits=body.credits,
        scopes=body.scopes,
        rate_limit_per_minute=body.rate_limit_per_minute,
        daily_credit_limit=body.daily_credit_limit,
        monthly_credit_limit=body.monthly_credit_limit,
        expires_at=body.expires_at,
        audience=body.audience,
    )


@router.get("/keys", operation_id="list_keys", dependencies=OPERATOR_ONLY)
def list_keys():
    return keys_service.list_keys()


@router.post("/keys/{key_id}/rotate", operation_id="rotate_key", dependencies=OPERATOR_ONLY)
def rotate_key(key_id: str):
    return keys_service.rotate_key(key_id)


@router.post("/keys/{key_id}/revoke", operation_id="revoke_key", dependencies=OPERATOR_ONLY)
def revoke_key(key_id: str):
    return keys_service.revoke_key(key_id)


@router.get("/webhooks", operation_id="list_webhooks", dependencies=WEBHOOKS_MANAGE)
def list_webhooks():
    return {"data": webhook_service.list_endpoints()}


@router.post("/webhooks", status_code=201, operation_id="create_webhook", dependencies=WEBHOOKS_MANAGE)
def create_webhook(body: WebhookIn):
    return webhook_service.create_endpoint(
        url=body.url,
        events=body.events,
        description=body.description,
    )


@router.delete("/webhooks/{endpoint_id}", operation_id="delete_webhook", dependencies=WEBHOOKS_MANAGE)
def delete_webhook(endpoint_id: int):
    webhook_service.delete_endpoint(endpoint_id)
    return {"deleted": True, "id": endpoint_id}


@router.post("/webhooks/{endpoint_id}/test", operation_id="test_webhook", dependencies=WEBHOOKS_MANAGE)
def test_webhook(endpoint_id: int):
    return webhook_service.test_endpoint(endpoint_id)


@router.get("/webhooks/{endpoint_id}/deliveries", operation_id="list_webhook_deliveries", dependencies=WEBHOOKS_MANAGE)
def list_webhook_deliveries(
    endpoint_id: int,
    limit: int = Query(50, ge=1, le=200),
    offset: int = 0,
):
    return webhook_service.list_deliveries(endpoint_id, limit=limit, offset=offset)


@router.post(
    "/webhooks/{endpoint_id}/rotate-secret",
    operation_id="rotate_webhook_secret",
    dependencies=WEBHOOKS_MANAGE,
)
def rotate_webhook_secret(endpoint_id: int, body: WebhookRotateSecretIn | None = None):
    return webhook_service.rotate_secret(
        endpoint_id,
        secret=body.secret if body else None,
        overlap_seconds=body.overlap_seconds if body else None,
    )


@router.post(
    "/webhooks/{endpoint_id}/deliveries/{delivery_id}/replay",
    operation_id="replay_webhook_delivery",
    dependencies=WEBHOOKS_MANAGE,
)
def replay_webhook_delivery(endpoint_id: int, delivery_id: int):
    return webhook_service.replay_delivery(endpoint_id, delivery_id)


@router.get("/export", dependencies=DATASETS_READ)
def export(
    format: str = "parquet",
    day: str | None = None,
    include_provenance: bool = False,
):
    result = export_service.export_slice(
        format, day, include_provenance=include_provenance
    )
    return FileResponse(path=result["path"], media_type=result["media_type"], filename=result["filename"])


@router.get("/export/slice", dependencies=DATASETS_READ)
def export_slice(
    format: str = "parquet",
    country: str | None = None,
    industry: str | None = None,
    role: str | None = None,
    company: str | None = None,
    date_from: str | None = None,
    date_to: str | None = None,
    day: str | None = None,
    include_provenance: bool = False,
):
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
    return FileResponse(path=result["path"], media_type=result["media_type"], filename=result["filename"])


@router.get("/dataset", dependencies=DATASETS_READ)
def dataset():
    return export_service.dataset_summary()


@router.get("/dataset/days", dependencies=DATASETS_READ)
def dataset_days():
    days = export_service.list_days()
    return {"total": len(days), "data": days}


@router.get("/dataset/sample", dependencies=DATASETS_READ)
def dataset_sample(limit: int = Query(1000, ge=1, le=10000)):
    return JSONResponse(export_service.sample_payload(limit))
