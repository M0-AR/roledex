# Roledex Product Specification

Status: verified against the repository at v0.2.0 (2026-12-20).  
Scope: next product release on top of the local Roledex implementation.

## 1. Product thesis

Roledex is a local-first, auditable job-market data service for developers and AI agents. It competes with hosted LinkedIn job-data APIs such as LinkFetch by being:

- **Transparent**: every job change is timestamped and field-level auditable.
- **Portable**: SQLite + Parquet/CSV/JSONL exports with checksums and manifests.
- **Agent-ready**: REST + MCP with the same auth and credit model.
- **Compliance-conscious**: public guest job pages only, explicit outbound-network policy, redaction by default, no logged-in LinkedIn automation.
- **Honest about limits**: no claim of LinkFetch-scale volume; data coverage is measured and published.

It is not a LinkedIn account automation product. The existing account-layer endpoints are deterministic local simulations and make no LinkedIn network calls.

## 2. Verified current state (v0.2.0)

Verified by `144 passed` in the local test suite and a live smoke run on port 8010.

### Auditable job events

- New `job_events` table with `job_id`, `event`, `changed_json`, `observed_at`.
- Events recorded by the collector during create, update, detail refresh, close, reopen and by-id recovery:
  `job.created`, `job.updated`, `job.closed`, `job.reopened`, `job.recovered`.
- `changed` contains field-level `{"from": ..., "to": ...}` objects for canonical job fields.
- REST:
  - `GET /v1/jobs/{job_id}/events?limit=&offset=`
  - `GET /v1/changes?since=&event=&limit=&offset=`

### Signed webhooks

- Tables: `webhook_endpoints`, `webhook_deliveries`.
- REST:
  - `GET /v1/webhooks`
  - `POST /v1/webhooks` (`url`, `events`, `description`)
  - `DELETE /v1/webhooks/{id}`
  - `POST /v1/webhooks/{id}/test`
  - `GET /v1/webhooks/{id}/deliveries`
- Subscription events: `*` or any of `job.created`, `job.updated`, `job.closed`, `job.reopened`, `job.recovered`, `watchlist.run.completed`, `dataset.finalized`, `webhook.test`.
- Signing secret is returned only at creation; list/get responses expose `secret_suffix`.
- Delivery headers: `X-Roledex-Event`, `X-Roledex-Delivery`, `X-Roledex-Signature`.
- Signature format: `t=<unix>,v1=<hex hmac-sha256(secret, "<t>." + body)>`.
- Delivery attempts, status code, error, attempts and delivered timestamp are persisted.
- Bounded retries for `408/425/429/500/502/503/504` and transport errors.
- Job events and `watchlist.run.completed` dispatch after the transaction commits; finalized datasets dispatch from the scheduler.

### Usage visibility

- `GET /v1/usage?limit=` returns a masked key, name, current credits, credits-enabled flag, totals (events/spent/refunded/net), per-operation usage and recent credit events.
- Unknown custom keys still return `401 invalid_key`.

### Status and data policy

- Public `GET /status` and `GET /v1/status` expose sanitized database counts, dataset summary, scheduler state, webhook counts and last collector run.
- Public `GET /v1/data-policy` documents scope, source, storage, outbound network, redaction, retention, deletion and contact.

### Contract and versioning

- API/version constant is `0.2.0`; OpenAPI currently has 61 operations.
- New operations have explicit stable `operation_id` values.
- Documentation updated in `/llms.txt`, `README.md` and `.env.example`.

## 3. Target users and jobs

### Primary: AI/agent developers building labor-market workflows

Jobs:
- Search jobs and companies through REST or MCP.
- Subscribe to changes and build downstream alerts or sync pipelines.
- Track usage and budget per API key.
- Export reproducible daily datasets.

Success criteria:
- One authenticated integration path for REST and MCP.
- Stable identifiers, cursorable change feeds and verifiable webhooks.
- Clear cost/quota feedback and no surprise failures.

### Secondary: data engineers and analysts

Jobs:
- Pull daily Parquet/CSV/JSONL slices.
- Verify row counts, columns and file checksums via manifests.
- Inspect data quality/fill and provenance.

Success criteria:
- Deterministic exports, documented field semantics and retention/deletion controls.

### Operator of a local instance

Jobs:
- Run collection, configure credentials/webhooks and inspect health.
- Avoid automated account risk and understand outbound network calls.

Success criteria:
- Local-only defaults, explicit policy endpoint and safe failure behavior.

## 4. Requirements for the next release

### Must have

- **AUTH-1**: MCP authentication supports OAuth 2.1 (or a documented resource-server token flow) and does not require API keys in query strings.
- **AUTH-2**: API-key lifecycle: create, list masked keys, rotate, revoke/disable, optional scopes and per-key quotas.
- **EVENT-1**: Change feed supports cursor/stable ordering, retention policy and filtering by job/company/event.
- **WH-1**: Webhook idempotency and replay: every delivery has a stable event ID; operator can retry a failed delivery without creating duplicate logical events.
- **WH-2**: Secret rotation with overlap and signature key versioning.
- **USAGE-1**: Usage reports support date ranges and per-operation budgets; enforce optional per-key daily/monthly quotas.
- **DATA-1**: Provenance per job: source endpoint/kind, first/last observed, detail source, extraction method and confidence; expose via API and export where applicable.
- **POLICY-1**: Configurable retention and deletion endpoint/CLI for jobs, events, deliveries and exports with an audit record.
- **CONTRACT-1**: Explicit `operation_id` for every REST operation and a contract test that fails on removal/rename or duplicate IDs.
- **OBS-1**: Structured request/collector logs with request IDs, webhook delivery metrics and readiness/liveness separation.

### Should have

- **UI-1**: Developer console tab showing status, usage, webhooks, recent changes and export manifests.
- **MCP-1**: MCP tools for job changes, usage and webhook status without duplicating REST business logic.
- **QUALITY-1**: Per-field fill/quality trends and a documented methodology for any published coverage claims.
- **DATASET-1**: Dataset manifest schema versioning, row-level provenance version and backward-compatibility policy.
- **SANDBOX-1**: Demo/sandbox mode seeded with deterministic fixture data and no outbound network access.

### Must not

- Log in to LinkedIn, automate authenticated account surfaces, bypass robots/ToS controls or sell unlicensed LinkedIn data.
- Store raw emails/phones/profile URLs in job descriptions when redaction is enabled.
- Return webhook secrets after creation.
- Claim LinkFetch-scale volumes or benchmark scores without reproducible evidence.

## 5. Competitive facts and claim status

Verified by direct fetch on 2026-12-20. External figures remain vendor-reported and are not independently audited.

### LinkFetch pricing (verified)

- `/pricing` and `/llms.txt`: 500 free credits on signup; one-off packs 1,000 credits $19, 5,000 $79, 20,000 $189, 100,000 $399, 500,000 $999; bought credits valid 12 months; no subscription; one LinkedIn seat free, extra seats $29/month; Dodo Payments is Merchant of Record.
- Dataset files: $1 per 10,000 jobs for slices, up to 10,000 free; last 12 months (about 100M postings) $299; up to 5 years $699; older years and daily feed quoted.
- Conflict: `/linkedin-jobs-data-pricing` (prices checked 2026-12-04) still says “the whole last year … for $500” and “heading for half a billion jobs back to 2009 on request.” Current `/pricing`, `/data` and `/linkedin-jobs-dataset` say $299/$699. Treat $500 and “back to 2009” as stale copy until LinkFetch resolves it.
- Datacircle’s LinkFetch page (last updated 2026-12-06) lists only four plans (free, $19, $79, $189) and omits the $399/$999 packs, so it is not a complete price sheet.

### LinkFetch volume and coverage (verified, with inconsistencies)

- `/linkedin-jobs-dataset` (fresh as of 2026-12-18) and `/data`: 550M public LinkedIn job postings over the last 5 years; **421M ready today**, the rest added daily; about 270,000 new jobs/day; 28.8M found in job search since 2026-04-27 plus 392M recovered by job id; 1.2M hiring companies; 228 countries; 30 columns.
- `550M` is therefore a stated 5-year archive target/projection, not the currently downloadable count; use **421M ready today** if citing current inventory.
- `/llms.txt` says “about 100 million LinkedIn job postings collected since April 2026, roughly 300,000 new ones a day from 218 regions.” This conflicts in wording with 421M ready and in details with 270k/day and 228 countries; likely stale copy mixing the 100M last-12-months figure with collection-since-April language. Do not repeat as a single consistent claim.
- Fill rates measured across the archive on 2026-11-30: `job_id` 100%, `title` 100%, `title_id` 84.6%, `description_html` 99.9%, `source` 100%, `salary_raw`/`salary_min`/`salary_max` 13.2%, `applicant_count` 5.5%. `/data` rounds salary to ~13% and applicants to ~5%.
- Freshness/model: daily file per UTC day of first sighting, finalized two days later with row counts and checksums; older jobs may carry month-level posting precision.

### Datacircle benchmark (verified, low-confidence)

- Datacircle says it was founded by Wayne Hamadi, does not sell APIs, and no provider paid for ranking; it publishes benchmark rows on Kaggle with weights: price 40, accuracy 40, cost to get started 10, bundled calls 10, performance 10. The FAQ says the total is scaled to 100, but those stated weights sum to 110, so the aggregation is ambiguous.
- Test scope for the company-data benchmark: up to 20 companies, sent between 2026-10-19 and 2026-11-30; some providers received fewer inputs; accuracy is scored against live providers; ranking is grouped by accuracy bands before overall score.
- Datacircle’s `/linkfetch` page (2026-12-06) says LinkFetch ranks **90th of 98** company-data API providers with best plan **46.8/100**, and that it **has not run LinkFetch through the job search API benchmark** (nor company search/job details benchmarks). The `/best-linkedin-company-data-api` page (updated 2026-12-14) says **97 providers**, conflicting with 98 on the LinkFetch page.
- Treat 46.8/100 as a small-sample, single-category signal about LinkFetch’s company-data API, not a quality measure of its jobs API. It is not an independent audit and not a benchmark of Roledex.

### Auth and compliance (earlier research; recheck before external copy)

- LinkFetch publishes 32 OpenAPI operations / 32 MCP tools and documents MCP auth via `Authorization: Bearer <key>` or a query-string URL (`?key=<key>`) for clients that only accept URLs. This conflicts with MCP 2026-07-28 guidance against access tokens in URI query strings.
- LinkFetch compliance messaging conflicts on whether LinkedIn session cookies are sent/stored by extension and cloud modes; legal risk from LinkedIn terms and GDPR remains material.

Sources checked 2026-12-20: `linkfetch.io/pricing`, `linkfetch.io/llms.txt`, `linkfetch.io/data`, `linkfetch.io/linkedin-jobs-dataset`, `linkfetch.io/linkedin-jobs-data-pricing`, `datacircle.dev/linkfetch`, `datacircle.dev/faq`, `datacircle.dev/best-linkedin-company-data-api`, `kaggle.com/datasets/waynehams/gtm-api-benchmarks`.

## 6. Non-functional requirements

- **Local-first**: default host `127.0.0.1`; no cloud dependency for core search/export.
- **Reliability**: SQLite WAL; write transactions short; external webhook calls occur after commit.
- **Security**: no secrets in logs or list responses; public status/policy endpoints expose only sanitized aggregates; auth default remains opt-in for local use but documented for exposure.
- **Performance**: search/API p95 under 250 ms for the local dataset; webhook delivery attempts bounded by `ROLEDEX_WEBHOOK_TIMEOUT_SECONDS`, `ROLEDEX_WEBHOOK_MAX_ATTEMPTS`, `ROLEDEX_WEBHOOK_BACKOFF_SECONDS`.
- **Compatibility**: existing REST paths and response shapes remain backward compatible unless a version bump is explicit.

## 7. Acceptance criteria

- `pytest -q` passes.
- `node --check app/ui/static/app.js` passes when UI changes exist.
- Live smoke covers `/health`, `/status`, `/v1/data-policy`, `/v1/usage`, `/v1/webhooks` CRUD/test/deliveries and change endpoints.
- OpenAPI operations have unique explicit `operation_id` values and contract tests cover key routes.
- No hidden outbound calls in tests; webhook tests use a mocked transport.
- README, `/llms.txt` and `.env.example` match the implementation.

## 8. Open questions

1. Should hosted/multi-tenant deployment be a product goal, or should Roledex remain single-operator local-first with optional self-hosted exposure?
2. Is a paid data redistribution license required for commercial dataset sales, and which jurisdiction(s) apply?
3. What retention defaults should apply to job events and webhook delivery payloads?
4. Should the next release expose MCP tools for new capabilities or keep REST-only until auth hardening ships?
