# Roledex

**See the job market as a living system.**

[Product preview](preview.html) · [Interactive demo](demo/) · [Knowledge Lattice](preview.html#lattice) · [Academy](preview.html#academy) · [🌱 Beginner guide — read this and you are a professional](#-beginner-guide--read-this-and-you-are-a-professional)

**MIT licensed · local-first · no sign-up required for the preview.**

**Live demo:** [https://m0-ar.github.io/roledex/](https://m0-ar.github.io/roledex/) — preview, Knowledge Lattice, Academy and static workspace demo, served from this repository by GitHub Pages.

![Roledex demo walkthrough — hero, workspace views and dataset export](docs/assets/demo-walkthrough.gif)

## Executive abstract

Roledex is an MIT-licensed, local-first job-market data service for people and agents. It collects public job listings politely, stores every claim beside its evidence in one portable SQLite database, and exposes that same index as an eight-view workspace, a documented REST API, 36 MCP tools and reproducible Parquet, CSV and JSONL datasets.

For an executive, the point is simple: **decisions about hiring, customers and markets should rest on data you can inspect and reproduce — not on a black box.** Roledex runs on one machine. Every collected job carries provenance, every change produces an auditable event, quality numbers ship with their method and sample size, and exports carry manifests and SHA-256 checksums. No LinkedIn login is required or supported; the account layer is a deterministic local simulation for learning and testing.

The bundled demonstration snapshot contains **220 active roles, 175 employers and 543 people**, served by **74 REST operations across 63 paths, 36 MCP tools and 8 workspace views**. Everything is reproducible locally with Python 3.12+ and `uv`.

- **See it now:** [preview.html](preview.html) — the real workspace loaded from a bundled snapshot, a 3D systems game and an 18-question Academy, all running as static files.
- **Read the evidence:** [docs/PRODUCT-SPEC.md](docs/PRODUCT-SPEC.md) and [docs/UI.md](docs/UI.md) describe the product contract and verification record.
- **Run it locally:** [Quickstart](#quickstart) takes four commands.
- **Put it online:** [GitHub Pages](#github-pages) explains how the static preview is published from this repository.

## Contents

- [Executive abstract](#executive-abstract)
- [What Roledex does](#what-roledex-does)
- [Who it is for](#who-it-is-for)
- [Preview it without installing anything](#preview-it-without-installing-anything)
- [🌱 Beginner guide — read this and you are a professional](#-beginner-guide--read-this-and-you-are-a-professional)
- [The Knowledge Lattice and the Roledex Academy](#the-knowledge-lattice-and-the-roledex-academy)
- [The workspace: eight views](#the-workspace-eight-views)
- [Architecture](#architecture)
- [Quickstart](#quickstart)
- [CLI reference](#cli-reference)
- [REST API](#rest-api)
- [Auth, API keys and scopes](#auth-api-keys-and-scopes)
- [Credits](#credits)
- [MCP server](#mcp-server)
- [Data, exports and provenance](#data-exports-and-provenance)
- [Change events, webhooks, retention and deletion](#change-events-webhooks-retention-and-deletion)
- [Quality: measured, not assumed](#quality-measured-not-assumed)
- [Security, privacy and honest limits](#security-privacy-and-honest-limits)
- [Configuration](#configuration)
- [Verification and testing](#verification-and-testing)
- [GitHub Pages](#github-pages)
- [Contributing](#contributing)
- [License](#license)

## What Roledex does

| Capability | What it gives you |
| --- | --- |
| **Static product preview** | `preview.html` tours the real workspace, plays the 24-signal Knowledge Lattice and runs the 18-question Academy. It needs only a static file server. |
| **Local workspace** | Eight no-build views served at `/`: Overview, Jobs, Companies, Watchlists, Leads, Account, Dataset and Insights. |
| **Market Atlas** | An interactive 3D graph of the index with reduced-motion and SVG fallback states. |
| **Polite collector** | Public guest job pages only, with randomized pacing, backoff, bounded detail fetches, closed-job detection and redaction. |
| **One portable index** | SQLite in WAL mode with FTS5 full-text search — jobs, provenance, events, leads, watchlists, webhooks and the simulated account graph in one file. |
| **REST API** | 74 operations across 63 paths with explicit `operation_id`s, OpenAPI at `/docs` and an agent guide at `/llms.txt`. |
| **MCP server** | 36 typed tools over Streamable HTTP at `/mcp`, with the same auth, scopes, credits and limits as REST and `confirm=true` on every write. |
| **Datasets** | A canonical 30-column dataset in Parquet, CSV and JSONL; daily manifests with SHA-256 checksums; opt-in 11-column provenance exports. |
| **Evidence trail** | Per-job provenance, field-level job change events, a cursorable change feed, and HMAC-signed webhooks with replay. |
| **Governance** | API-key lifecycle with scopes and quotas, local credit counters, configurable retention and audited range deletion. |
| **Simulated account layer** | A deterministic local graph for people, companies, posts, connections, invitations and messages. It never contacts LinkedIn. |
| **CLI** | `roledex init-db`, `serve`, `collect`, `fetch-job`, `probe`, `export-day`, `retention`, `delete` and `stats`. |

## Who it is for

- **Executives** — *“What is really happening in our market, and can I trust the number?”* See hiring direction, employer activity, coverage and quality at a glance through the Market Atlas and KPI overview, then share a reproducible export. Every metric states its sample size and definitions.
- **Businesses** — *“Where should we hire, sell or expand next?”* Turn public job signals into watchlists for target roles, company and people context, and lead lists your team can work.
- **Researchers** — *“Can someone reproduce this finding next year?”* Build a dated dataset with typed columns, manifests, SHA-256 hashes, per-job provenance and a field-level change history.
- **Analysts** — *“Can I query this without repairing a scraper?”* Work with a canonical 30-column dataset in SQLite and Parquet, full-text search, quality snapshots and fill rates with documented predicates.
- **Beginners** — *“Where do I start?”* Follow the [Beginner guide](#-beginner-guide--read-this-and-you-are-a-professional), try the product preview, play the Knowledge Lattice and take the Academy. No data-engineering background is assumed.
- **Developers and agents** — *“Can I build on this today?”* Call 74 REST operations or 36 MCP tools, inspect the MIT-licensed no-build codebase, and extend the collector, workspace or CLI on your terms.

## Preview it without installing anything

Open the live site at **[m0-ar.github.io/roledex](https://m0-ar.github.io/roledex/)**, or open **[preview.html](preview.html)** in a browser served from a local clone (GitHub's file viewer shows its HTML source rather than the rendered page). The preview is a static site with three parts:

1. **Live product preview** — the real Roledex interface reading a bundled snapshot inside an embedded frame. Use the eight tabs to switch views, or the six workflow shortcuts to jump straight to a task (find a role, track an employer, save a search, work a lead list, export a dataset, read the evidence). Searches, saves, watchlist runs, messages, downloads and retention runs all work. Refresh resets the snapshot; your real database is never touched.
2. **The Knowledge Lattice** — a 24-signal, 6-cluster systems game with keyboard support, a 2D fallback and no timer.
3. **The Roledex Academy** — 18 questions with an explanation for every answer and a best score kept in your browser.

The bundled snapshot (`demo/`, 6.7 MB total) contains 220 active roles, 175 employers and 543 people, with a finalized daily cohort for 2026-12-19 (220 rows). It is served without a backend by `demo/assets/api-shim.js`; downloads are real bundled Parquet files and mutations live in browser memory.

To view the static preview locally over HTTP:

```bash
python3 -m http.server 8020 --bind 127.0.0.1
# open http://127.0.0.1:8020/preview.html
```

The preview iframe loads the demo from `demo/`, so serve it over HTTP rather than opening the file directly. Port 8020 keeps the application's default port 8000 free.

![Roledex product preview](docs/assets/social-preview.png)

## 🌱 Beginner guide — read this and you are a professional

New to job-market data, SQLite, APIs or agents? Follow this path once, in order. Each step takes minutes, and nothing leaves your machine unless you choose to publish the static files.

1. **Click through the workspace.** Open `preview.html`, then the **Jobs** tab. Search for `data engineer`, filter by country, and open a role. Read its description, salary and provenance before moving on. Try **Companies**, **Watchlists**, **Leads**, **Account**, **Dataset** and **Insights** the same way: each tab is one real view of the product.
2. **Download a dataset.** In the **Dataset** tab, download the full-index Parquet or CSV file. Notice that the page also lists the 30 canonical columns and the available daily cohort. The file you receive is the same format researchers and analysts use.
3. **Play the Knowledge Lattice.** Twenty-four prompts cover the six layers of the system: Index, Collect, Data, Evidence, Network and Interface & Agents. A wrong choice explains why; a right choice lights a node. Finish all 24 signals.
4. **Take the Academy.** Answer 18 questions about how the system works. Every answer comes with a short explanation, and your best score is kept locally. A score of 16 or higher earns *Market systems architect*.
5. **Install Roledex locally.** Run the four [Quickstart](#quickstart) commands, open `http://127.0.0.1:8000/` and confirm the workspace looks the same as the preview — now backed by your own database.
6. **Collect something of your own.** In **Watchlists**, add a saved search (try `data engineer` in `US`) and click **Run now**. Or run `.venv/bin/roledex collect --limit 20` in another terminal. New roles appear under **Jobs** with provenance and events.
7. **Ask the API a question.** Open `http://127.0.0.1:8000/docs` for the interactive OpenAPI reference, or try:
   ```bash
   curl -s http://127.0.0.1:8000/v1/stats
   curl -s "http://127.0.0.1:8000/v1/jobs?q=data%20engineer&country=US&limit=5"
   ```
8. **Make a dated dataset.** Export a day, then inspect its manifest and query the Parquet file:
   ```bash
   .venv/bin/roledex export-day --include-provenance
   ls data/days
   .venv/bin/python -c "import duckdb; print(duckdb.sql(\"select count(*) from 'data/days/day=YYYY-MM-DD/jobs.parquet'\"))"
   ```
   Replace `YYYY-MM-DD` with the folder name printed by `ls`.
9. **Connect an agent.** Add the [MCP client config](#mcp-server) to your MCP client and ask it to `get_stats` or `search_jobs`. Every write tool asks for confirmation before changing anything.
10. **Read the evidence and run the tests.** Skim [Quality](#quality-measured-not-assumed) and [Security, privacy and honest limits](#security-privacy-and-honest-limits), then run `.venv/bin/pytest -q`. All 144 tests run offline against a temporary data directory.

**Plain-language glossary**

| Term | What it means here |
| --- | --- |
| Collector | The worker that reads public job pages, waits between requests, and retries politely when a site asks it to slow down. |
| Index | The local SQLite database holding jobs and everything around them; FTS5 is its built-in full-text search index. |
| Watchlist | A saved search that can run on demand or on a schedule. |
| Lead | A job, company, person or post you saved for follow-up. |
| Provenance | The “where did this come from, how was it extracted, and how sure are we?” record attached to every job. |
| Event | A timestamped record of what changed on a job: created, updated, closed, reopened or recovered. |
| Webhook | A signed HTTP callback Roledex sends when an event happens, with stored deliveries, retries and replay. |
| MCP | Model Context Protocol — a standard way for agents to call Roledex's tools at `/mcp`. |
| Scope | A permission attached to an API key, such as `jobs:read` or `datasets:read`. |
| Parquet | A typed, compressed columnar file for analysis, exported beside CSV, JSONL and a manifest with checksums. |
| Snapshot | A dated, self-contained copy of data or the demo; the static demo is one. |

Work through this path once and the system stops being a black box. You will know more than most interview candidates.

## The Knowledge Lattice and the Roledex Academy

![Knowledge Lattice gameplay](docs/assets/lattice-game.gif)

The **Knowledge Lattice** turns the system's design decisions into a game. Each of 24 prompts describes a real Roledex trade-off, and the player clicks the matching glowing node across six clusters:

| Cluster | What it covers |
| --- | --- |
| **Index** | SQLite, WAL mode, FTS5 and one canonical schema. |
| **Collect** | Public guest endpoints, pacing, backoff, detail refreshes and watchlists. |
| **Data** | Daily snapshots, typed Parquet, manifests, checksums and retention. |
| **Evidence** | Provenance, quality snapshots, field-level events and signed webhooks. |
| **Network** | The simulated local account, safety warm-up and graph workflows. |
| **Interface & Agents** | REST, MCP, scopes, credits, confirmations and error codes. |

- Every mission has four choices and a one-line explanation that reinforces the real design rule.
- Play with the mouse, with the keyboard alone (the four signal buttons plus Next), or in 2D — WebGL is an enhancement, not a requirement. With `prefers-reduced-motion`, the scene starts paused and can be resumed explicitly.
- Progress is stored in `localStorage` under `roledex_lattice_progress_v1`, survives reloads, and can be reset at any time. After the 24th signal, choose **Finish the Lattice** to see the completion card.

The **Roledex Academy** is a no-timer, 18-question learning lab across the same six chapters. Every answer explains itself, the best score is stored under `roledex_academy_v1`, and the tiers are *Curious explorer* (0–7), *Data scout* (8–11), *Signal analyst* (12–15) and *Market systems architect* (16–18). Nothing is sent anywhere; it is a browser-only study aid.

## The workspace: eight views

| **Overview**<br>![Overview — KPI cards, Market Atlas and workflow shortcuts](docs/assets/workspace-overview.webp) | **Jobs**<br>![Jobs — filters, role results and a job dossier](docs/assets/workspace-jobs.webp) |
| :---: | :---: |
| **Companies**<br>![Companies — employer cards and company profile](docs/assets/workspace-companies.webp) | **Watchlists**<br>![Watchlists — saved searches with run and pause actions](docs/assets/workspace-watchlists.webp) |
| **Leads**<br>![Leads — lead lists, filters and saved leads](docs/assets/workspace-leads.webp) | **Account**<br>![Account — simulated account summary, connections and conversations](docs/assets/workspace-account.webp) |
| **Dataset**<br>![Dataset — coverage KPIs, downloads and column definitions](docs/assets/workspace-dataset.webp) | **Insights**<br>![Insights — index KPIs, distributions, quality and governance](docs/assets/workspace-insights.webp) |

| View | What you can do |
| --- | --- |
| **Overview** | Read KPI cards, explore the interactive 3D Market Atlas, see skill demand and quality summaries, review recently indexed roles and collection activity, and jump to common workflows. |
| **Jobs** | Search and filter by query, company, country, seniority, employment type, workplace, salary and skills; sort by relevance or recency; open a dossier with description, salary, skills, provenance and lead saving. |
| **Companies** | Search and filter employers, open a company profile with employees, posts and linked open roles, and follow a company in the local simulation. |
| **Watchlists** | Create saved searches, run them on demand, pause or activate them, inspect last-run results and delete them. |
| **Leads** | Switch between lead lists, filter by list or name, refresh leads and jump back to the saved role, company, person or post. |
| **Account** | Exercise the deterministic local simulation: limits, connections, invitations, conversation threads and replies, people search, profiles and invitations. It is clearly labelled as a simulation and never contacts LinkedIn. |
| **Dataset** | Review coverage KPIs, download the full index or the latest daily cohort in Parquet, CSV or JSONL, and inspect day manifests and canonical column definitions. |
| **Insights** | Read index distributions by country, company and skill, review quality methodology, check governance settings and run retention or audited range deletion. |

The workspace is a no-build frontend served by the same FastAPI process. Desktop uses a persistent sidebar and side detail panels; phone and tablet layouts use off-canvas navigation and detail drawers with Back/Escape close. The Atlas supports WebGL, reduced motion and an accessible SVG fallback. Details are in [docs/UI.md](docs/UI.md).

## Architecture

```mermaid
flowchart LR
    SRC["Public guest job pages"] -->|"paced collection + redaction"| COL["Collector"]
    COL --> DB[("SQLite WAL + FTS5<br/>jobs, provenance, events, leads,<br/>watchlists, webhooks, account graph")]
    SCH["Scheduler"] --> COL
    SCH --> EXP
    DB --> API["FastAPI"]
    API --> UI["Workspace · 8 views"]
    API --> REST["REST API · 74 operations"]
    API --> MCP["MCP server · 36 tools"]
    API --> EXP["Exports"]
    EXP --> FILES[("data/days + data/exports<br/>Parquet, CSV, JSONL, manifests")]
    DB --> WH["Signed webhooks"]
```

Five layers, each with one job:

1. **Collect** — public guest job pages with randomized delays, exponential backoff on 429/5xx, a hard stop on auth walls, bounded detail fetches and redaction before storage.
2. **Store and index** — one SQLite file in WAL mode with FTS5: jobs, companies, provenance, events, leads, watchlists, webhooks and the simulated account graph.
3. **Serve** — FastAPI exposes REST, the workspace and MCP from one process sharing the same policies, scopes, quotas and local credit accounting.
4. **Prove** — dated Parquet/CSV/JSONL exports with manifests and SHA-256 hashes, field-level change events and HMAC-signed webhooks.
5. **Explain** — quality snapshots with methodology, sample size and field predicates attached, so numbers can be defended.

| Path | Purpose |
| --- | --- |
| `app/main.py` | FastAPI application, lifespan, static UI and MCP mounting, public status and policy routes. |
| `app/api/` | REST route modules for jobs, companies, leads, accounts, admin, exports, keys, events, webhooks and model-backed helpers. |
| `app/service/` | Domain logic: collection support, canonical schema, provenance, quality, exports, events, webhooks, credits, keys, retention, accounts. |
| `app/collector/` | Guest search and detail parsing, normalization, redaction, pacing and run orchestration. |
| `app/mcp_server.py` | MCP tools, bearer auth, scope checks and write confirmations. |
| `app/cli.py` | `roledex` command-line entry point. |
| `app/ui/` | Workspace template, CSS, JavaScript, on-demand Atlas module, vendored Three.js 0.180.0 and self-hosted Manrope/JetBrains Mono fonts. |
| `preview.html`, `preview/` | Public showcase: demo shell, 3D Knowledge Lattice, Academy and demo styles. |
| `demo/` | Generated static demo with bundled snapshot, API shim and Parquet downloads. |
| `scripts/build_demo.py` | Rebuilds `demo/` from a running Roledex instance. |
| `docs/` | Product specification, implementation plan, UI notes and README/demo images. |
| `tests/` | Offline pytest suite (144 tests). |

## Quickstart

Requirements: Python 3.12+ and [`uv`](https://docs.astral.sh/uv/).

```bash
cd roledex
uv venv .venv
uv pip install --python .venv/bin/python -e ".[dev]"

.venv/bin/roledex init-db
.venv/bin/roledex serve
```

Open `http://127.0.0.1:8000/` for the workspace, `/docs` for OpenAPI, `/llms.txt` for the agent-oriented endpoint guide and `/mcp` for MCP. Auth is off by default (`ROLEDEX_API_KEY=lf_local`): requests without credentials use the configured key, and keys are never accepted in query strings.

Add a watchlist in the **Watchlists** tab and click **Run now**, or run collection from the CLI:

```bash
.venv/bin/roledex collect --limit 20
```

Where things live: the SQLite database is `data/roledex.db`; daily cohorts are written to `data/days/day=YYYY-MM-DD/`; filtered and ad-hoc exports go to `data/exports/`. Copy `.env.example` to `.env` to change host, port, scheduler, pacing, retention or model endpoints.

## CLI reference

| Command | Purpose |
| --- | --- |
| `roledex serve [--host H] [--port P] [--reload]` | Serve the API, MCP, UI and background scheduler. |
| `roledex collect [--watchlist ID] [--limit N]` | Run collection now. |
| `roledex fetch-job JOB_ID [JOB_ID ...]` | Fetch jobs directly by LinkedIn job id, using canonical source `id`. |
| `roledex probe --keywords K --location L [--geo-id G]` | Probe the live LinkedIn search page size. |
| `roledex export-day [--day YYYY-MM-DD] [--include-provenance]` | Build a dated Parquet snapshot with a manifest. |
| `roledex retention [--actor NAME]` | Apply configured retention cutoffs now and write an audit record. |
| `roledex delete --from YYYY-MM-DD --to YYYY-MM-DD [--actor NAME]` | Delete jobs, dependent rows, webhook history and dated exports in an inclusive range. |
| `roledex stats` | Print index statistics as JSON. |
| `roledex init-db` | Create or upgrade the SQLite schema. |

## REST API

Base URL `http://127.0.0.1:8000`. The API has 74 operations across 63 paths; `/llms.txt` is the complete agent-readable reference and `/docs` is the OpenAPI UI.

- `GET /v1/jobs` — filters `q`, `company`, repeatable `country`/`seniority`/`employment`, `workplace`, `posted=24h|3d|7d|30d`, `salary=1`, `skills=python,sql`, `sort=relevance|newest`, `limit` (default 25), `page` or `offset`, `include_closed=1`
- `GET /v1/jobs/{job_id}` — full description, skills, salary detail, links and `provenance` (source endpoint/kind, extraction method, first/last observed, detail source and confidence)
- `GET /v1/jobs/{job_id}/events` and `GET /v1/changes` — auditable job-change history and global change feed (`cursor`, `since`, `event`, `category`, `job_id`, `company`, `limit`, `offset`)
- `GET /v1/companies` — `q`, `industry`, `country`, `size`, `hiring=1`, `profiled=1`, `limit`, `page`/`offset`; `GET /v1/companies/{id|slug|name}`
- `GET /v1/stats`, `GET /v1/quality` (latest/history snapshots plus `sample_size` and per-field methodology), `GET /v1/runs`, `GET /v1/usage`
- `GET|POST /v1/watchlists`, `GET|PATCH|DELETE /v1/watchlists/{id}`, `POST /v1/watchlists/{id}/run`
- `GET|POST /v1/lead-lists`, `GET|POST /v1/leads` (job, company, person or post leads)
- `POST /v1/ai/score|classify|extract|write` — `{"records":[{"type":"job","id":1001}], "instruction":"..."}` (1–25 records; optional model-backed helpers)
- Account layer: `GET /v1/accounts`, `GET /v1/accounts/{id}/me`, people/profiles/posts search, LinkedIn companies, employees, company posts, follow, connections, invitations, conversations, messages, reactions, comments, saved jobs
- Datasets: `GET /v1/dataset`, `/v1/dataset/days`, `/v1/dataset/sample?limit=1000`
- Exports: `GET /v1/export?format=parquet|csv|jsonl&day=YYYY-MM-DD` and `GET /v1/export/slice?country=&industry=&role=&company=&date_from=&date_to=&day=`; pass `include_provenance=true` to append opt-in provenance columns after the canonical 30
- Webhooks: `GET|POST /v1/webhooks`, `DELETE /v1/webhooks/{id}`, `POST /v1/webhooks/{id}/test`, `POST /v1/webhooks/{id}/rotate-secret`, `GET /v1/webhooks/{id}/deliveries`, `POST /v1/webhooks/{id}/deliveries/{delivery_id}/replay`
- Policy enforcement (operator key only): `GET /v1/retention`, `POST /v1/retention/run`, `GET /v1/deletions`, `POST|DELETE /v1/deletions` (inclusive `date_from`/`date_to`)
- Public status and policy: `GET /status`, `GET /v1/status`, `GET /v1/data-policy`
- `GET /health`, `GET /metrics`, `GET /llms.txt` (public)

List responses use `{"total", "total_capped", "page", "limit", "data"}`; errors use `{"error": {"code", "message"}}`. Repeatable job filters accept arrays (`?country=US&country=GB`).

## Auth, API keys and scopes

Auth is off by default (`ROLEDEX_API_KEY=lf_local`): requests without credentials use the configured key. When `ROLEDEX_AUTH_REQUIRED=true`, `/v1/*` routes require a key. REST accepts `Authorization: Bearer <key>` or `X-Api-Key: <key>`; MCP accepts only `Authorization: Bearer <key>`. Keys are never accepted in query strings. Missing credentials return 401 `unauthorized`; an explicitly supplied invalid, revoked, expired or disabled key returns 401 `invalid_key`.

`ROLEDEX_API_KEY` is the bootstrap operator key. It can create, list, rotate and revoke keys through the operator-only endpoints:

- `POST /v1/keys` with `{"name", "credits", "scopes", "rate_limit_per_minute", "daily_credit_limit", "monthly_credit_limit", "expires_at", "audience"}` returns the new key once.
- `GET /v1/keys` lists keys with masked values and usage fields.
- `POST /v1/keys/{key_id}/rotate` replaces the secret; the old key stops working immediately.
- `POST /v1/keys/{key_id}/revoke` disables the key permanently.

Scopes are `jobs:read` (jobs, companies, leads, optional model helpers, watchlists, stats, quality, runs, changes, usage and the corresponding MCP tools), `datasets:read` (dataset and export routes plus MCP `export_slice`), `webhooks:manage` (webhook routes) and `account:write` (simulated account routes and the account MCP tools). `scopes` omitted or `null` grants all four; `[]` grants none. The operator key cannot be rotated or revoked through the API, and non-operator keys receive 403 `forbidden` on `/v1/keys` routes.

Optional per-key limits: `expires_at` is UTC ISO-8601; `rate_limit_per_minute` defaults to `ROLEDEX_RATE_LIMIT_PER_MINUTE` (600, `0` disables rate limiting); `daily_credit_limit` and `monthly_credit_limit` are UTC-day/UTC-month net credit caps (`0` or omitted disables the cap); `audience` defaults to `ROLEDEX_MCP_AUDIENCE` (`roledex-mcp`) and must match for MCP authentication. Over-limit requests return 429 `rate_limited` or `quota_exceeded`.

## Credits

Credits are local counters, not real billing. Each request that costs credits is checked atomically, recorded in `credit_events`, and returns `x-credits-remaining` (dynamic model calls also return `x-credits-cost`). Unknown custom keys return `invalid_key` (401); an exhausted key returns `out_of_credits` (402). Set `ROLEDEX_CREDITS_ENABLED=false` to disable charging; `ROLEDEX_FREE_CREDITS` sets the initial balance for lazily created keys.

- Jobs/companies search/get: 1 each. Score/classify/extract/write helpers: 1 per record (max 25, prechecked before calling the model).
- Account: list accounts 0; me 1; people search/person 5; person posts 3; LinkedIn companies 5; employees 5; company posts 3; follow 2; connections/invitations 1; send invitation 10; conversations/conversation 1; send message 3; posts search 5; post 1; reactions 3; react 2; comment 5; save job 1.
- Leads, lead lists, watchlists, stats, quality, runs, datasets, exports, usage, webhooks, status and data-policy: free.

## MCP server

Streamable HTTP endpoint: `http://127.0.0.1:8000/mcp` — stateless, served by the same process as the REST API.

MCP authenticates resource-server bearer tokens (Roledex API keys): send `Authorization: Bearer <key>` and never place keys in query strings. With `ROLEDEX_AUTH_REQUIRED=true`, unauthenticated requests return 401 with `WWW-Authenticate: Bearer resource_metadata="<public-url>/.well-known/oauth-protected-resource/mcp"`; invalid, revoked, expired or wrong-audience keys return 401 `invalid_token`. A valid key missing the scope required by a tool receives HTTP 403 `insufficient_scope` with `WWW-Authenticate` including `scope="<required scope>"` and the same metadata URL. Protected-resource metadata is published at `/.well-known/oauth-protected-resource/mcp` and `/.well-known/oauth-protected-resource`; set `ROLEDEX_PUBLIC_URL` to the externally visible base URL (and optionally `ROLEDEX_MCP_AUTHORIZATION_SERVER`) when running behind a proxy.

Example client config when auth is enabled:

```json
{
  "mcpServers": {
    "roledex": {
      "type": "http",
      "url": "http://127.0.0.1:8000/mcp",
      "headers": {
        "Authorization": "Bearer lf_your_key"
      }
    }
  }
}
```

The 36 tools, grouped:

- **Jobs, companies and stats (5):** `search_jobs`, `get_job`, `search_companies`, `get_company`, `get_stats`
- **Model-backed helpers (4):** `ai_score`, `ai_classify`, `ai_extract`, `ai_write` (require a configured model endpoint)
- **Leads and watchlists (5):** `list_leads`, `save_lead`, `list_lead_lists`, `list_watchlists`, `add_watchlist`
- **Exports (1):** `export_slice`
- **Simulated account and network (21):** `list_accounts`, `get_my_profile`, `search_people`, `get_person`, `get_person_posts`, `search_linkedin_companies`, `get_company_employees`, `get_company_posts`, `follow_company`, `list_connections`, `list_invitations`, `send_invitation`, `list_conversations`, `get_conversation`, `send_message`, `search_posts`, `get_post`, `get_post_reactions`, `react_to_post`, `comment_on_post`, `save_job`

`export_slice` accepts optional `include_provenance=true` and returns the exported `columns`; the default remains the canonical 30 columns. The tool list is deterministic and every tool carries MCP annotations (`readOnlyHint`, `openWorldHint`) so clients can gate calls. MCP calls draw from the same per-key credit balance, rate/quota limits and safety limits, and each tool requires its scope (`jobs:read`, `datasets:read` for `export_slice`, or `account:write` for account tools). Every write tool (`save_lead`, `add_watchlist` and the account writes) requires both its scope and `confirm=true` after showing the user what will be sent; otherwise it returns `confirmation_required` and does nothing.

## Data, exports and provenance

- **SQLite database:** `data/roledex.db` — jobs, job provenance, deletion audit, companies, watchlists, leads, collector runs, daily quality snapshots, credits/events, job change events, webhook endpoints/deliveries/outbox, accounts, simulated LinkedIn people/companies/posts/connections/messages and the FTS5 index.
- **Canonical dataset (`data.jobs`, 30 columns):** `GET /v1/dataset` returns columns, fill and coverage; `GET /v1/dataset/days` lists exports; `GET /v1/dataset/sample` returns up to 10,000 jobs with field coverage and redaction notes.
- **Opt-in provenance columns (11):** `include_provenance=true` appends `source_kind`, `source_endpoint`, `extraction_method`, `confidence`, `first_observed_at`, `last_observed_at`, `detail_source`, `detail_endpoint`, `detail_extraction_method`, `detail_confidence`, `detail_observed_at`. Default exports keep the canonical 30 columns.
- **Daily files:** `data/days/day=YYYY-MM-DD/jobs.parquet`, `jobs.csv`, `jobs.jsonl` and `manifest.json` (row count, columns, SHA-256 per file). The scheduler writes the previous day at `ROLEDEX_EXPORT_HOUR_UTC:ROLEDEX_EXPORT_MINUTE_UTC` and finalizes dated manifests at day D+3 00:00 UTC (`ROLEDEX_DATASET_FINALIZE_DELAY_DAYS=2`).
- **Filtered slices:** `GET /v1/export/slice?format=&country=&industry=&role=&company=&date_from=&date_to=&day=` writes files under `data/exports/`.
- **Salary normalization:** keeps the original range plus annualized USD equivalents when currency or period must be converted.

Every collected job has a `job_provenance` row recording the search or recovery source endpoint/kind, extraction method, first/last observation times, detail source/endpoint/extraction method, detail observation time and a confidence score (`0.95` JSON-LD detail, `0.8` HTML detail, `0.75` view fallback, `0.5` card-only, `0.7` other). Jobs created before provenance tracking or seeded outside the collector derive a fallback provenance from row metadata (`derived: true`). `GET /v1/jobs/{job_id}` always includes `provenance`; exports include the 11 extra provenance columns only when `include_provenance=true`.

## Change events, webhooks, retention and deletion

Every collected job records an auditable event (`job.created`, `job.updated`, `job.closed`, `job.reopened`, `job.recovered`) with an observed timestamp and field-level `changed` object. Read them per job with `GET /v1/jobs/{job_id}/events` or globally with `GET /v1/changes`. The feed supports stable event-id pagination (`cursor`, ascending `id > cursor`) with `next_cursor`/`has_more`, plus `since`, `event`, `category`, `job_id`, `company`, `limit` and `offset`. Responses include `retention` metadata (`policy`, `days`, oldest/newest event IDs and timestamps, `cursor_before_retention`, `cursor_expired`).

Subscribe to change events with `POST /v1/webhooks` (`{"url","events":["job.created",...],"description":"..."}`); `*` subscribes to everything. The response returns the signing secret once; list endpoints expose only `secret_suffix` (and previous-secret metadata during rotation). Deliveries carry an event-level idempotency key (`X-Roledex-Idempotency-Key`/`Idempotency-Key`), `X-Roledex-Event`, `X-Roledex-Event-Id`, `X-Roledex-Delivery`, `X-Roledex-Signature-Version` and `X-Roledex-Signature: t=<unix>,v1=<hex hmac-sha256(secret, '<t>.'+body)>`. `POST /v1/webhooks/{id}/rotate-secret` accepts optional `secret` and `overlap_seconds`; during overlap the signature includes two `v1=` values (previous and current), and responses mask stored secrets. `POST /v1/webhooks/{id}/deliveries/{delivery_id}/replay` replays the stored payload and event ID in the same delivery row with a fresh signature. Delivery attempts and status are stored and retried with bounded backoff; responses are capped by `ROLEDEX_WEBHOOK_MAX_RESPONSE_BYTES`, and errors are classified as `timeout`, `transport_error`, `retryable_http`, `http_error`, `response_too_large` or `unexpected_error`. Events dispatch after commit through the `webhook_outbox` table (`webhooks.drain_outbox()`), so collected job events, `watchlist.run.completed` and `dataset.finalized` dispatch once even across restarts. Supported events: `job.created`, `job.updated`, `job.closed`, `job.reopened`, `job.recovered`, `watchlist.run.completed`, `dataset.finalized`, `webhook.test`.

`GET /v1/usage` reports the calling key masked, current credits, totals, spend by operation and recent credit events. `GET /status`/`GET /v1/status` report database counts, dataset finalization, scheduler and webhook state; `GET /v1/data-policy` describes scope, source, storage, outbound requests, redaction, active retention settings and deletion controls.

**Retention.** `ROLEDEX_JOB_RETENTION_DAYS`, `ROLEDEX_JOB_EVENT_RETENTION_DAYS`, `ROLEDEX_WEBHOOK_DELIVERY_RETENTION_DAYS` and `ROLEDEX_EXPORT_RETENTION_DAYS` default to `0` (disabled). When set, the scheduler runs a retention sweep every `ROLEDEX_RETENTION_INTERVAL_MINUTES` (default 360), and `POST /v1/retention/run` or `roledex retention` runs it on demand. Old jobs are removed with their provenance, events, leads, saved-job references and matching webhook history; old event rows, old deliveries, processed outbox rows and dated exports/slices are pruned per category; pending outbox rows are never dropped by age.

**Deletion.** `POST|DELETE /v1/deletions` (or `roledex delete --from ... --to ...`) deletes jobs whose `first_seen_at` falls in the inclusive range, plus dependent rows, webhook deliveries/outbox payloads for those jobs and records dated in the range, and export day directories plus ad-hoc export files modified in the range. Every range deletion and retention run is recorded in `deletion_audit` with actor, dates, counts and removed file paths, readable via `GET /v1/deletions`. Deleting a webhook endpoint also removes its deliveries.

## Quality: measured, not assumed

`GET /v1/quality` returns the latest daily snapshot, `sample_size` (equal to `total_jobs`) and `methodology` with per-field definitions and fill predicates. Rates are computed only over jobs in the local index; they are not external market-coverage or quality claims.

The bundled snapshot illustrates the honesty: 220 active jobs, 100% filled title/company/location/description/posted date, 99.5% skills, 59.1% seniority and 30% salary. Those numbers describe **that snapshot**, and the workspace and preview show the sample size beside them.

## Security, privacy and honest limits

- **Collector boundary:** public LinkedIn guest endpoints only (`/jobs-guest/jobs/api/...`); never logs in and never touches authenticated surfaces. Pacing uses randomized delays (`ROLEDEX_REQUEST_DELAY_MIN`/`MAX`), retry with exponential backoff on 429/5xx, user-agent rotation on 999 blocks, and a hard stop on 403/auth walls.
- **Per-run limits:** page-size probe (10 or 25), bounded pages/cards, a detail-fetch budget, `detail_refresh_days` so existing jobs are not refetched every run, closed-job detection on 404/410 or empty detail, repost detection via a stable dedupe hash, and redaction of emails/phones/profile URLs in stored descriptions (`ROLEDEX_REDACT`, on by default).
- **By-id recovery:** `roledex fetch-job JOB_ID ...` fetches the guest job posting URL directly, inserts or refreshes the job with canonical source `id`, marks closed jobs, and updates derived quality/dedupe fields.
- **Robots:** `robots.txt` is fetched per host. The LinkedIn guest jobs path is disallowed by robots.txt; the default policy `warn` logs this once and continues. Set `ROLEDEX_ROBOTS_POLICY=block` to refuse instead.
- **Account layer is a simulation:** `/v1/accounts` describes a local deterministic LinkedIn-style account keyed to the API key (the settings key maps to `acc_local`; other keys get deterministic account ids). A new account gets a deterministic directory derived from local companies plus synthetic example companies, seeded connections, one received invitation and one conversation. People, posts, connections and messages are all local rows; no LinkedIn credentials or network calls are used.
- **Simulated safety limits:** warm up over three weeks (`.25/.5/.75/1.0`): daily/weekly caps apply to profile views, people searches, connection requests, messages and posts. Paused accounts return `account_paused` (423); capped actions return `rate_limited` (429, with reset information). Set `ROLEDEX_ACCOUNT_WORKING_HOURS_ONLY=true` to restrict actions to 08:00–20:00 UTC.
- **Defaults are local:** host binds to `127.0.0.1`, auth is off by default for local ease, and keys never travel in query strings. Set `ROLEDEX_AUTH_REQUIRED=true` before exposing the API.
- **Honest limits:** the database describes what has been collected; it is not the whole market. Quality rates are local fill rates, not coverage claims. The workspace targets current evergreen browsers. CSV descriptions can contain embedded newlines, so JSONL is authoritative for record counts. The no-WebGL Atlas fallback favors stability and accessibility over label spacing.

**Legal note:** the collector reads public job pages through LinkedIn's guest endpoints, similar to what a logged-out visitor sees. Public-page scraping has legal precedent in the US (hiQ Labs v. LinkedIn), but LinkedIn's user agreement restricts automated access and robots.txt disallows the guest jobs path. This project does not automate logged-in accounts; the account-layer endpoints and MCP account tools are local deterministic simulations and never contact LinkedIn. You are responsible for how you use the collector; prefer official APIs or licensed data for commercial redistribution.

## Configuration

All settings use the `ROLEDEX_` environment prefix or a `.env` file in the project root. See [`.env.example`](.env.example) for the complete list. Common groups:

- **Server and storage:** `ROLEDEX_HOST`, `ROLEDEX_PORT`, `ROLEDEX_DATA_DIR`, `ROLEDEX_DB_PATH`
- **Auth and MCP:** `ROLEDEX_AUTH_REQUIRED`, `ROLEDEX_API_KEY`, `ROLEDEX_PUBLIC_URL`, `ROLEDEX_MCP_AUDIENCE`, `ROLEDEX_MCP_AUTHORIZATION_SERVER`, `ROLEDEX_RATE_LIMIT_PER_MINUTE`
- **Credits:** `ROLEDEX_CREDITS_ENABLED`, `ROLEDEX_FREE_CREDITS`
- **Scheduler and collection:** `ROLEDEX_SCHEDULER_ENABLED`, `ROLEDEX_COLLECT_INTERVAL_MINUTES`, `ROLEDEX_REQUEST_DELAY_MIN`/`MAX`, `ROLEDEX_ROBOTS_POLICY`, `ROLEDEX_DETAIL_BUDGET_PER_RUN`, `ROLEDEX_MAX_PAGES_PER_RUN`, `ROLEDEX_MAX_JOBS_PER_RUN`, `ROLEDEX_DETAIL_REFRESH_DAYS`
- **Exports:** `ROLEDEX_EXPORT_HOUR_UTC`, `ROLEDEX_EXPORT_MINUTE_UTC`, `ROLEDEX_DATASET_FINALIZE_DELAY_DAYS`, `ROLEDEX_SAMPLE_SIZE`
- **Webhooks:** `ROLEDEX_WEBHOOKS_ENABLED`, `ROLEDEX_WEBHOOK_TIMEOUT_SECONDS`, `ROLEDEX_WEBHOOK_MAX_ATTEMPTS`, `ROLEDEX_WEBHOOK_BACKOFF_SECONDS`, `ROLEDEX_WEBHOOK_MAX_RESPONSE_BYTES`, `ROLEDEX_WEBHOOK_SECRET_OVERLAP_SECONDS`, `ROLEDEX_WEBHOOK_OUTBOX_CLAIM_TIMEOUT_SECONDS`
- **Retention:** `ROLEDEX_JOB_RETENTION_DAYS`, `ROLEDEX_JOB_EVENT_RETENTION_DAYS`, `ROLEDEX_WEBHOOK_DELIVERY_RETENTION_DAYS`, `ROLEDEX_EXPORT_RETENTION_DAYS`, `ROLEDEX_RETENTION_INTERVAL_MINUTES`
- **Optional model endpoints:** `ROLEDEX_OLLAMA_URL`, `ROLEDEX_OLLAMA_MODEL` (default `qwen3:8b`) or `ROLEDEX_LLM_BASE_URL`, `ROLEDEX_LLM_API_KEY`, `ROLEDEX_LLM_MODEL`. Without one, `POST /v1/ai/*` returns `503 ai_not_configured`. Each call accepts up to 25 records.

## Verification and testing

```bash
.venv/bin/pytest -q
node --check app/ui/static/app.js
node --check app/ui/static/market-scene.mjs
node --check preview/preview.js
node --check preview/preview-3d.mjs
```

- **Test suite:** `144 passed` offline; tests use a temporary data directory and never hit the network.
- **Static workspace:** desktop, phone (390×844) and tablet (768×1024) browser passes cover the Market Atlas states and interactions, API-key dialog, search/filter chips, pagination, job detail, lead saving, company navigation, follow/employees/posts, account messaging and invitations, watchlist create/run/pause/delete, dataset downloads, governance retention/deletion, reduced motion and forced no-WebGL fallback — with zero console, page or network errors against the local server. The record and its caveats are in [docs/UI.md](docs/UI.md).
- **Static product preview:** browser checks verify the eight demo tabs and keyboard roving focus, lazy iframe loading and posters, all six workflow shortcuts, clipboard copy with fallback, all 24 Lattice signals with persistence and completion, all 18 Academy questions and best-score persistence, no horizontal overflow at 390 px, reduced-motion behavior and 2D gameplay — with no page errors.
- **Demo snapshot:** 220 roles, 175 employers, 543 people, 4 leads, 1 finalized day and two real Parquet downloads (`roledex-2026-12-19.parquet` and its provenance variant). The static demo passes deep-link, write-flow, download, mobile and offline checks with no console errors.
- **Live Pages check (2026-12-27):** `https://m0-ar.github.io/roledex/` is served from `main` / `(root)`; the root redirect preserved query and hash, the preview embedded the chosen demo view, the Dataset tab, Lattice WebGL initialization and a direct `demo/?tab=stats#stats` deep link all worked with no page errors or failed local requests.
- **API counts:** 74 REST operations across 63 paths, each with a unique `operation_id`; 36 deterministic MCP tools.

## GitHub Pages

GitHub Pages is enabled for this repository: **Deploy from a branch → `main` → `/ (root)`**, published at **[https://m0-ar.github.io/roledex/](https://m0-ar.github.io/roledex/)**. The setup is reproducible in any fork:

1. Push the repository to GitHub on the `main` branch.
2. In **Settings → Pages → Build and deployment**, choose **Deploy from a branch**, branch **`main`**, folder **`/ (root)`**, then **Save**.
3. The root `index.html` redirects `/` to `./preview.html` while preserving the query string and hash. `.nojekyll` disables Jekyll processing so all static assets are served as-is.
4. Open `https://<owner>.github.io/<repository>/` for the preview, or link directly to `preview.html`, `demo/`, `preview.html#lattice` and `preview.html#academy`.

The published site is entirely static: `preview.html`, `preview/`, `demo/` and `docs/assets/`. No backend, database or scheduled job is needed for the preview, and the live workspace at port 8000 is only for local or self-hosted use. Company logos inside the demo point to external image hosts and may be blocked offline; every local script, style, font, dataset and image is bundled.

To refresh the static demo after changing the API or seeding new data, snapshot a running instance:

```bash
# terminal 1: a quiet local instance for the capture (scheduler off, credits off)
ROLEDEX_SCHEDULER_ENABLED=false ROLEDEX_CREDITS_ENABLED=false .venv/bin/roledex serve --port 8010

# terminal 2: rebuild demo/ in place
python3 scripts/build_demo.py --base-url http://127.0.0.1:8010 --api-key lf_local
```

The script reads a fixed set of endpoints, downloads the latest day's Parquet files, writes `demo/assets/snapshot.json`, `demo/assets/downloads.json` and the Parquet downloads, then prints row counts and byte size. Review the regenerated screenshots and GIFs if the UI changed.

## Contributing

Contributions are welcome. Keep changes small and verifiable:

1. Run `.venv/bin/pytest -q` before and after your change.
2. Preserve the public contracts: REST operation IDs, list/error envelopes, MCP tool names and annotations, static asset paths (`/static/app.js`, `/static/app.css`), and the no-build frontend.
3. Add a test for any behavior change and update the relevant doc (`README.md`, `docs/UI.md` or `docs/PRODUCT-SPEC.md`).
4. For visual changes to `preview.html` or the workspace, refresh the affected files in `docs/assets/` and re-run the browser checks.
5. Do not add secrets, cookies, tokens or personal data to the repository; the `.env` file is ignored.

## License

MIT © 2026 Roledex contributors. See [LICENSE](LICENSE).

<!-- SPDX-License-Identifier: MIT -->
