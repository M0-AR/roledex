# Roledex Web UI

The UI is a single-page, no-build frontend served by FastAPI at `/`. It turns the local API into a workspace for searching roles, inspecting employers, monitoring watchlists, managing leads, exercising the simulated account layer, downloading datasets, and reviewing quality and governance evidence.

## Architecture

| File | Responsibility |
| --- | --- |
| `app/ui/templates/index.html` | Application shell, inline SVG icon sprite, eight view sections, API-key dialog and dataset/governance forms. |
| `app/ui/static/app.css` | Design tokens, dark/light themes, layouts, responsive drawers, reduced-motion rules and component styles. |
| `app/ui/static/app.js` | API client, in-memory state, renderers, event wiring, hash routing, theme/API-key persistence, dataset downloads and Atlas fallback. |
| `app/ui/static/market-scene.mjs` | Three.js Market Atlas scene, camera/orbit controls, picking, labels, tooltips and disposal. |
| `app/ui/static/vendor/` | Vendored Three.js 0.180.0 runtime and license. |
| `app/ui/static/fonts/` | Self-hosted Manrope and JetBrains Mono files with OFL licenses. |

There is no bundler or frontend build step. The browser loads one template, one stylesheet, one main script and the Atlas module on demand.

### Data and state

- `app.js` owns a small `state` object for the active view, pagination, selected job/company/person, loaded flags and request counters.
- `api()` calls the same `/v1/*` REST endpoints documented in the README. The API key is read from `localStorage.roledex_key` and sent as `X-Api-Key`.
- Views load lazily on first visit. Request counters discard stale responses when a user changes search filters or switches selections.
- All server-provided strings go through `esc()` before HTML insertion. Outbound links pass through `safeUrl()` and company logos through `safeLogo()`.
- Mutating flows use the real REST endpoints: saving leads, creating/running/pausing/deleting watchlists, sending messages, sending invitations, following companies, and running retention/deletion actions.
- Dataset download buttons use `/v1/export/slice` for full-index slices and `/v1/export?day=` for daily cohorts, restoring their icon/state after each download.

### Views

- **Overview**: Market Atlas, live summary, KPI cards, skill demand, quality summary, recently indexed roles and collection activity.
- **Jobs**: search/filter panel, result cards with pagination, active-filter chips and a job detail panel with provenance, skills and lead saving.
- **Companies**: employer search/filter, company cards and a profile panel with employees, posts, follow action and linked open roles.
- **Watchlists**: saved searches, create form, run/pause/activate/delete actions and result feedback.
- **Leads**: lead-list chips, list/name filtering, refresh and links back to saved roles.
- **Account**: simulated account summary and limits, connections, invitations, conversation thread/reply, and people search/profile/invitation flows.
- **Dataset**: coverage KPIs, full-index and daily downloads in Parquet/CSV/JSONL, day manifests and canonical column definitions.
- **Insights**: index KPIs, country/company/skill distributions, quality methodology, governance status, retention run and range deletion with audit history.

### Navigation, theme and keys

- The active view syncs with `location.hash` using `history.replaceState(null, "", "#" + tab)`.
- Tabs use `aria-current="page"` and the document title updates per view. An unknown hash falls back to Overview.
- Switching tabs resets scroll position and closes mobile drawers.
- Theme is stored in `localStorage.roledex_theme`; the inline `<head>` script applies it before first paint to prevent a flash.
- The API-key dialog saves to `localStorage.roledex_key`, masks the value by default and closes on Escape.
- Lead badges are refreshed once at startup for non-Overview views and kept in sync after save actions.

## Market Atlas

`createMarketScene()` in `market-scene.mjs` renders an interactive 3D graph with a live-index center, market nodes, employers, skill nodes and sampled role points. It supports hover tooltips, pointer selection, drag orbit, wheel/toolbar zoom, reset and pause/resume through the returned controls (`select`, `reset`, `zoom`, `setPaused`, `dispose`).

The Atlas has three required presentation states:

1. **Interactive WebGL**: Three.js is dynamically imported and the scene renders on the canvas. The accessible node list and table remain available alongside the canvas.
2. **Reduced motion**: with `prefers-reduced-motion: reduce`, the scene starts paused, the toolbar reports `Reduced motion · orbit paused`, CSS animations are disabled/reduced and the canvas stays static. The user can explicitly resume.
3. **No WebGL**: `webglAvailable()` probes WebGL support before importing Three.js. If unavailable, the UI renders an accessible SVG fallback with nodes, edges and labels; toolbar controls are disabled, no Three.js console errors are emitted, and static nodes remain selectable and can still drive market filtering.

Switching away from the Atlas disposes the renderer and releases its WebGL context; returning recreates the canvas before initialization.

## Responsive and accessible behavior

- **Breakpoints**: `1350px` turns the Jobs detail panel into an off-canvas drawer; `1180px` stacks split pages and turns company details into an off-canvas drawer; `1024px` turns the sidebar into an off-canvas drawer with scrim and Escape close; `920px` and `760px` refine Atlas, filter and grid layouts for tablet and phone.
- **Company details on small screens**: the empty placeholder is not shown above the company list. Selecting a company opens a right-side/tablet drawer or a full-width mobile drawer with a Back to companies button; Escape and tab changes close it. Desktop keeps the sticky side panel.
- **Overflow**: `html`/`body` use `overflow-x: clip`; off-canvas panels use `visibility: hidden` while closed so hidden content does not affect layout or horizontal scrolling.
- **Accessibility**: skip link, landmarks, labelled navigation, `aria-current`, `aria-expanded`/`aria-controls`, live regions for async content, focusable buttons for interactive cards, keyboard-openable job cards, labelled form controls and visible focus styles. The Atlas always includes a focusable node list/table and an SVG fallback.
- **State handling**: loading skeletons/spinners, empty states, inline errors with retry actions, toast feedback and button busy/disabled states cover async and failure paths.

## Verification

Verified on 2026-12-24 against an isolated `ROLEDEX_DATA_DIR` with the scheduler disabled:

- `.venv/bin/pytest -q` — `144 passed`.
- `node --check app/ui/static/app.js` and `node --check app/ui/static/market-scene.mjs` — pass.
- Desktop browser pass — 51/51 checks covering Atlas states and interactions, API-key dialog, search/filter chips, pagination, job detail, lead saving, company navigation and theme persistence.
- End-to-end write-flow browser pass — company follow/employees/posts and linked role opening, account messaging and invitations, watchlist create/run/pause/delete, lead filters, full-index and daily downloads, governance retention and deletion, with zero console/page/network errors against the local server.
- Responsive and accessibility browser pass — 390×844 phone and 768×1024 tablet layouts, sidebar/detail drawer open and close behavior, company detail drawer, hash navigation and invalid-hash fallback, reduced-motion behavior, and forced no-WebGL fallback, with no horizontal overflow and zero console/page/network errors.

## Notes and limitations

- CSV downloads can contain embedded newlines inside quoted descriptions, so splitting CSV text on line breaks is not a reliable row count; JSONL is authoritative for record counts.
- The no-WebGL fallback prioritizes stability and accessibility over label spacing; labels may overlap at narrow widths.
- The UI targets current evergreen browsers and vendors its runtime/font assets so the local workspace works offline.
