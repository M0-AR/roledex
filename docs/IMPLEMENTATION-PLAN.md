# Roledex Implementation Plan

Status: planning document for the release following v0.2.0.  
Product requirements are in `docs/PRODUCT-SPEC.md`.

## 1. Principles

- Build on the existing SQLite/FastAPI/FastMCP architecture; avoid parallel frameworks.
- Preserve compatibility for existing REST paths and the 36-tool MCP surface unless a versioned change is approved.
- Keep external calls (webhooks, AI, collection) out of database write transactions.
- Verify each slice with tests, contract checks and a live smoke run before moving on.
- Do not add LinkedIn account automation or claims that depend on unverified LinkFetch figures.

## 2. Phase 0 — v0.2.0 foundation (completed)

Delivered:

- `job_events` schema, event service, collector/recovery integration and REST endpoints.
- `webhook_endpoints`/`webhook_deliveries`, signed delivery, bounded retries, CRUD/test/deliveries endpoints.
- Per-key usage endpoint and masked key reporting.
- Public status and data-policy endpoints.
- OpenAPI version/operation IDs for new routes, docs updates, and regression test for date-dependent export manifest.
- Verification: `123 passed`; JS syntax check passed; live smoke on port 8010 passed.

Acceptance already met:

- Existing tests and new platform tests pass.
- Webhook delivery can be tested without network via mocked `_post`.
- `/status`, `/v1/data-policy`, `/v1/usage` return 200 on a fresh database.

## 3. Phase 1 — Auth, keys and MCP hardening (completed)

Goal: make a networked deployment safe and let an operator manage keys without editing SQLite.

Verification: `128 passed`; OpenAPI operation IDs unique; JS syntax check passed; live smoke on port 8010 with auth required passed; `README.md`, `/llms.txt` and `.env.example` updated.

Tasks:

1. **API key lifecycle**
   - Add `api_keys` fields: `disabled_at`, `last_used_at`, optional `expires_at`, `scopes`, per-key quota fields.
   - Add admin routes (operator key only): create/list/rotate/revoke; list responses mask keys.
   - Keep `lf_local` lazy creation behavior for local default.
   - Acceptance: revoked key gets `401 invalid_key`; rotated key works while old key stops; masked list never returns full key.

2. **MCP auth**
   - Select and implement one supported MCP auth flow (OAuth 2.1/resource-server bearer tokens or documented token-only transport) with audience validation and minimal scopes.
   - Remove any documentation or config that places keys in query strings.
   - Acceptance: unauthenticated MCP request returns 401; valid token works; scope mismatch returns 403; tests cover challenge/metadata endpoints.

3. **Scopes and safety limits**
   - Define scopes (`jobs:read`, `datasets:read`, `webhooks:manage`, `account:write`) and enforce at REST + MCP.
   - Add per-key rate limits; retain existing simulated-account safety limits.
   - Acceptance: scope tests per route; MCP write tools require both scope and `confirm=true`.

Dependencies: none beyond v0.2.0.  
Risk: FastMCP auth APIs may require migration; spike in a branch before touching tool definitions.

## 4. Phase 2 — Events and webhook reliability (completed)

Verification: `138 passed`; JS syntax check passed; OpenAPI operation IDs unique (69 operations); live smoke on port 8010 passed.

Tasks:

1. **Change feed contract**
   - Add stable cursor (event id), `job_id` filter, event category filter and retention metadata.
   - Add `GET /v1/changes` cursor pagination while keeping `since` behavior.
   - Acceptance: no duplicate or skipped events across sequential cursor pages; ordering test with concurrent inserts.

2. **Webhook delivery robustness**
   - Add event-level idempotency key and delivery replay endpoint (`POST /v1/webhooks/{id}/deliveries/{delivery_id}/replay`).
   - Add secret rotation (`POST /v1/webhooks/{id}/rotate-secret`) with two active signing secrets during overlap.
   - Add response body size limit and explicit timeout/error classification.
   - Acceptance: failed delivery can be replayed without changing event ID; both signatures validate during overlap; no secrets in logs.

3. **Dispatch coverage**
   - Ensure all collected job events, watchlist runs and finalized datasets dispatch exactly once after commit.
   - Add a transactional outbox or persisted pending-event table if multi-worker deployment is introduced.
   - Acceptance: integration test with subscribed endpoint and mocked transport counts each event once.

Acceptance met:

- Sequential cursor pages neither duplicate nor skip events across concurrent inserts; `since` behavior remains compatible.
- Failed deliveries replay in place with the same event ID and idempotency key; both signing secrets validate during rotation overlap; secrets are masked in list/responses/logs.
- Transactional outbox dispatches collected job events, `watchlist.run.completed` and `dataset.finalized` once with mocked transport; failed deliveries remain recorded for manual replay.
- `README.md`, `/llms.txt`, `.env.example` and this plan document Phase 2 behavior and backpressure: retries are bounded per delivery (`ROLEDEX_WEBHOOK_MAX_ATTEMPTS`, `ROLEDEX_WEBHOOK_BACKOFF_SECONDS`), response bodies are capped (`ROLEDEX_WEBHOOK_MAX_RESPONSE_BYTES`), and outbox draining claims rows atomically with stale-claim recovery (`ROLEDEX_WEBHOOK_OUTBOX_CLAIM_TIMEOUT_SECONDS`).

Dependencies: Phase 1 for managing webhook endpoints if auth is enabled.  
Risk: webhook retries can slow a collection run; keep dispatch asynchronous or bounded and document backpressure.

## 5. Phase 3 — Provenance, quality and data policy enforcement (completed)

Delivered:

- `job_provenance` schema/migration (including `detail_observed_at`) and `deletion_audit` table/indexes; fixture cleanup covers both.
- Provenance persistence/lookup/export helpers (`app/service/provenance.py`) for card, detail, view-fallback and recovery paths, with fallback derivation for legacy/seeded jobs and confidence labels (`0.95` JSON-LD detail, `0.8` HTML detail, `0.75` view fallback, `0.5` card-only, `0.7` other).
- `JobDetail.provenance` and `GET /v1/jobs/{job_id}` provenance; opt-in `include_provenance` across daily export, slice export, REST `/v1/export*`, CLI `export-day` and MCP `export_slice` (canonical 30-column default unchanged; 11 provenance columns appended only when requested; manifest records `includes_provenance`).
- Policy enforcement service (`app/service/retention.py`): configurable job/event/delivery/export retention cutoffs, scheduled `retention` job and `retention_sweep`, CLI `retention` and `delete`, operator routes `GET /v1/retention`, `POST /v1/retention/run`, `GET /v1/deletions`, `POST|DELETE /v1/deletions`; range deletion removes jobs whose `first_seen_at` falls in the inclusive range, dependent rows, matching webhook deliveries/outbox rows and dated export files; every range deletion and retention run writes `deletion_audit`. Deleting a webhook endpoint also removes its deliveries.
- Quality methodology in `/v1/quality`: per-field definitions/fill predicates, sample-size definition, local-only scope note and snapshot `sample_size`; fixture test verifies documented percentages.
- Updated `README.md`, `/llms.txt`, `.env.example`, `/v1/data-policy` dynamic retention/deletion/quality text and this plan.

Verification: `144 passed`; OpenAPI 74 operations with unique operation IDs; `node --check app/ui/static/app.js` passed; live smoke on port 8010 with a clean data directory and scheduler disabled passed; `README.md`, `/llms.txt` and `.env.example` updated.

Tasks:

1. **Provenance model**
   - Add `job_provenance` (or columns) for source endpoint/kind, extraction method, first/last observed, detail source and confidence.
   - Include provenance in job detail API and optional export columns without breaking the canonical 30-column default.
   - Acceptance: collector test asserts source and detail provenance for card/detail/recovery paths.

2. **Policy enforcement**
   - Add configurable retention jobs/CLI for jobs, events, deliveries and exports.
   - Add deletion endpoint/CLI with an audit record; ensure webhook payloads/history are covered.
   - Acceptance: deleting a key/operator-selected date range removes the expected rows/files and records the action.

3. **Quality methodology**
   - Publish per-field fill definitions and sample sizes in `/v1/quality` or docs.
   - Acceptance: quality test fixtures produce documented percentages; no unsupported external coverage claims.

Dependencies: Phase 0 event schema.  
Risk: changing canonical export columns would break contracts; keep provenance opt-in or versioned.

## 6. Phase 4 — Dataset usability and developer console

Tasks:

1. **Export contract**
   - Add manifest `schema_version`, code/version info and deterministic `generated_at` test strategy.
   - Add a contract test that all operations have explicit unique `operation_id` values.
   - Acceptance: OpenAPI contract test fails on removed/renamed operation IDs; manifest validation passes for parquet/csv/jsonl.

2. **Developer console**
   - Extend the UI with tabs/cards for health/status, usage, webhooks and recent job events.
   - Keep the UI read-only for operations; use existing REST endpoints.
   - Acceptance: `node --check` passes plus live API smoke against the UI endpoints.

3. **Sandbox/demo mode**
   - Add `ROLEDEX_DEMO_MODE` or fixture seeding that disables collection/network and loads deterministic sample data.
   - Acceptance: demo mode serves representative search/events/exports with no outbound network.

Dependencies: Phase 1 auth for admin actions.  
Risk: UI scope creep; keep it a lightweight developer console.

## 7. Verification strategy

For every phase:

- Unit tests for pure logic and schema migration.
- API tests using `TestClient` and a fresh temporary database.
- Runner tests with `httpx.MockTransport` and zero network.
- Contract tests for OpenAPI operation IDs and exact MCP tool lists.
- Live smoke script against an isolated `ROLEDEX_DATA_DIR` on port 8010 with scheduler disabled.
- `node --check app/ui/static/app.js` when UI changes.
- Update `README.md`, `/llms.txt`, `.env.example` in the same change.

## 8. Definition of done

- Requirements in `docs/PRODUCT-SPEC.md` are mapped to tests or documented as deferred.
- Full test suite green; no unhandled network calls in tests.
- Live smoke passes on a clean data directory.
- No secrets exposed in responses/logs; policy and retention behavior documented.
- Remaining external market/legal claims are labeled verified or unresolved with evidence.
