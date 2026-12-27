export const CLUSTERS = [
  {
    id: "index",
    label: "Index",
    color: "#c8f25d",
    blurb: "A single local file holds canonical jobs, provenance and fast full-text search.",
    nodes: [
      {
        id: "sqlite-wal",
        label: "SQLite+WAL",
        summary: "Portable storage with safe concurrent reads and writes.",
        prompt: "A collector writes a fresh batch of jobs while analysts keep querying. Which foundation lets the reader and the writer work side by side?",
        insight: "SQLite in WAL mode gives Roledex a zero-ops portable store: readers see a consistent snapshot while a collector commits new jobs."
      },
      {
        id: "fts5",
        label: "FTS5",
        summary: "Local full-text search across titles, skills and descriptions.",
        prompt: "A user searches for “data engineer” across titles, skills and descriptions. Which local index makes that query fast?",
        insight: "FTS5 is SQLite’s full-text index. It ranks matching jobs locally, without shipping query text to a search cluster."
      },
      {
        id: "canonical-schema",
        label: "Canonical Job Schema",
        summary: "One predictable shape for every job row.",
        prompt: "Two source cards describe the same role with different labels. Which layer turns both into one consistent row?",
        insight: "The canonical schema normalizes titles, locations, employment types, salary estimates and timestamps so every API response and export shares one contract."
      },
      {
        id: "dedupe-reposts",
        label: "Dedupe & Reposts",
        summary: "Stable identity so reposted roles stay one role.",
        prompt: "A role is reposted a week later with a new source job ID. Which mechanism stops it from being counted as a brand-new opening?",
        insight: "Dedupe hashes and repost detection link fresh source IDs back to an existing canonical role, keeping counts and history honest."
      }
    ]
  },
  {
    id: "collect",
    label: "Collect",
    color: "#73b9ff",
    blurb: "Polite public collection with pacing, detail budgets and saved searches.",
    nodes: [
      {
        id: "public-guest-endpoints",
        label: "Public Guest Endpoints",
        summary: "Public job pages only — never a logged-in account.",
        prompt: "Roledex needs public job listings without touching a private account. Which boundary defines where it collects from?",
        insight: "The collector reads public guest job pages only. It never authenticates, never uses cookies and never automates a signed-in LinkedIn session."
      },
      {
        id: "pacing-backoff",
        label: "Pacing & Backoff",
        summary: "Random delays and bounded retries when the source pushes back.",
        prompt: "A request comes back with HTTP 429. Which behavior makes the collector slow down and retry without hammering the source?",
        insight: "Randomized pacing plus exponential backoff on 429/5xx — with a hard stop on 403 or an auth wall — keeps collection polite and predictable."
      },
      {
        id: "detail-fetch-redaction",
        label: "Detail Fetch & Redaction",
        summary: "Richer descriptions, with personal details stripped first.",
        prompt: "A job description contains an email address and phone number. Which stage enriches the job and removes those personal details before storage?",
        insight: "A bounded detail pass adds full descriptions and structured fields, then redacts emails, phone numbers and profile URLs before the row is stored."
      },
      {
        id: "watchlists",
        label: "Watchlists",
        summary: "Saved searches that can run on a schedule.",
        prompt: "An operator wants every new data role in Germany checked continuously. Which object stores that saved search?",
        insight: "A watchlist bundles keywords, location and filters. Running it updates matched jobs and can trigger a watchlist.run.completed webhook."
      }
    ]
  },
  {
    id: "data",
    label: "Data",
    color: "#f5c36b",
    blurb: "Reproducible daily exports with typed columns, checksums and cleanup controls.",
    nodes: [
      {
        id: "daily-export-snapshot",
        label: "Daily Export Snapshot",
        summary: "A dated cohort for every UTC day.",
        prompt: "Analysts need one reproducible file representing each UTC day of first sightings. Which artifact captures that daily cohort?",
        insight: "Each UTC day gets its own export cohort. Manifests finalize a few days later so late arrivals can settle before the snapshot is marked done."
      },
      {
        id: "typed-parquet",
        label: "Typed Parquet",
        summary: "Columnar analytics files with real types.",
        prompt: "A BI team wants compressed, columnar files with typed fields. Which export format fits?",
        insight: "Parquet stores typed columns efficiently for DuckDB, pandas and warehouses. CSV and JSONL remain available for spreadsheets and streaming."
      },
      {
        id: "checksums-manifest",
        label: "Checksums & Manifest",
        summary: "SHA-256 hashes, row counts and column lists.",
        prompt: "A pipeline must prove its download arrived intact. Which evidence pairs file hashes with row counts and columns?",
        insight: "Every dated export ships a manifest with row counts, the schema and a SHA-256 digest per file, so a consumer can verify what it received."
      },
      {
        id: "retention-deletion",
        label: "Retention & Deletion",
        summary: "Configurable cutoffs and audited range deletion.",
        prompt: "A privacy request asks for jobs first seen in a date range to be removed. Which controlled process handles it and leaves a record?",
        insight: "Retention and range deletion remove jobs plus dependent rows and exports, default to safe cutoffs, and write an auditable deletion_audit entry."
      }
    ]
  },
  {
    id: "evidence",
    label: "Evidence",
    color: "#76e3b0",
    blurb: "Every claim can point back to a source, a timestamp and a measured method.",
    nodes: [
      {
        id: "provenance",
        label: "Provenance",
        summary: "Source, method, observation time and confidence.",
        prompt: "A job detail must show where it came from and how confident extraction is. Which evidence layer records that?",
        insight: "Provenance records the source endpoint, extraction method, first/last observations and a confidence score, from 0.95 JSON-LD down to 0.5 card-only."
      },
      {
        id: "quality-snapshots",
        label: "Quality Snapshots",
        summary: "Measured local fill rates — never a market-wide claim.",
        prompt: "A dashboard reports that 66 of 220 active roles disclose salary. Which measured evidence supports that claim?",
        insight: "Quality snapshots compute fill rates over jobs in this local index and publish the methodology. They describe this dataset, not the whole market."
      },
      {
        id: "job-events",
        label: "Job Events",
        summary: "Field-level before/after history for every change.",
        prompt: "A stored job changes salary after a detail refresh. Which record captures the field-level before and after?",
        insight: "job_events logs created, updated, closed, reopened and recovered changes with a changed object of {from, to} values and an observed timestamp."
      },
      {
        id: "signed-webhooks",
        label: "Signed Webhooks",
        summary: "HMAC-signed deliveries with retries and replay.",
        prompt: "A downstream service needs to trust a change notification. Which mechanism signs event payloads with a rotating secret?",
        insight: "Deliveries carry an idempotency key and an HMAC-SHA256 signature, with bounded retries, replay and overlapping secrets during rotation."
      }
    ]
  },
  {
    id: "network",
    label: "Network",
    color: "#ff8980",
    blurb: "A clearly labeled local simulation for people, invitations and conversations.",
    nodes: [
      {
        id: "simulated-account",
        label: "Simulated Account",
        summary: "A persistent local account, deterministic and offline.",
        prompt: "The account workspace behaves like a local professional network but makes no network calls. Which boundary makes that explicit?",
        insight: "The account layer is a deterministic SQLite simulation keyed to an API key. It never logs in to or sends requests to LinkedIn."
      },
      {
        id: "safety-limits-warmup",
        label: "Safety Limits & Warm-up",
        summary: "Caps that scale up over three weeks.",
        prompt: "A new account’s action caps start lower and rise over three weeks. Which guardrail controls that?",
        insight: "Warm-up scales daily and weekly caps through 0.25, 0.5, 0.75 and 1.0 over three weeks, mirroring the safety habits of a human account."
      },
      {
        id: "people-companies-graph",
        label: "People & Companies Graph",
        summary: "People, companies, employees and posts in local rows.",
        prompt: "A user searches for people, opens a profile and views a company’s employees. Which local graph holds that data?",
        insight: "The simulated graph links accounts, people, companies, employees and posts. Reads are local; there are no hidden outbound calls."
      },
      {
        id: "invitations-conversations",
        label: "Invitations & Conversations",
        summary: "Connection requests and message threads, stored locally.",
        prompt: "A user sends a connection request and replies to a thread. Which workflow records both actions?",
        insight: "Invitations and conversations are persisted rows with status and messages, so a full networking workflow can be tested without touching a real account."
      }
    ]
  },
  {
    id: "interface",
    label: "Interface & Agents",
    color: "#c7b3ff",
    blurb: "The same capabilities served to people, services and AI agents.",
    nodes: [
      {
        id: "rest-api",
        label: "REST API",
        summary: "Documented HTTP endpoints with a predictable error shape.",
        prompt: "A browser or backend wants documented HTTP endpoints for jobs and companies. Which interface does it call?",
        insight: "The FastAPI surface publishes OpenAPI with stable operation IDs, list envelopes and structured errors. Keys travel in headers, never query strings."
      },
      {
        id: "mcp-server",
        label: "MCP Server",
        summary: "36 typed tools for AI agents over Streamable HTTP.",
        prompt: "An AI agent needs the same search and account tools over the Model Context Protocol. Which surface does it call?",
        insight: "The MCP server exposes 36 annotated tools over Streamable HTTP with bearer auth, scopes and confirm=true on every write tool."
      },
      {
        id: "keys-scopes-credits",
        label: "Keys/Scopes/Credits",
        summary: "Per-key scopes, quotas, rate limits and local credits.",
        prompt: "A team needs a key limited to dataset reads with its own quota. Which control plane handles that?",
        insight: "Operator-managed keys carry scopes, expiry, rate limits and daily/monthly quotas. Credits are local counters, not billing."
      },
      {
        id: "workspace-market-atlas",
        label: "Workspace & Market Atlas",
        summary: "Eight connected views and a 3D map of the index.",
        prompt: "A non-technical user wants to explore the index visually. Which product surface turns endpoints into an overview?",
        insight: "The no-build workspace ties all eight views together, and the interactive Market Atlas turns live index totals into an explorable 3D map."
      }
    ]
  }
];

export const MISSIONS = CLUSTERS.flatMap((cluster) =>
  cluster.nodes.map((node, nodeIndex) => ({
    id: node.id,
    clusterId: cluster.id,
    clusterLabel: cluster.label,
    color: cluster.color,
    nodeIndex,
    label: node.label,
    summary: node.summary,
    prompt: node.prompt,
    insight: node.insight
  }))
);

export const QUIZ = [
  {
    chapter: "Index",
    question: "Where does Roledex keep jobs, provenance and its full-text search index by default?",
    options: ["SQLite with WAL mode and FTS5", "A hosted Snowflake warehouse", "Browser localStorage only", "A Google Sheet per market"],
    answer: 0,
    explanation: "Roledex is local-first: one SQLite database in WAL mode with FTS5 handles jobs, search and provenance."
  },
  {
    chapter: "Index",
    question: "What does FTS5 give the Jobs view?",
    options: ["A font fallback for long titles", "Local full-text search over titles, skills and descriptions", "A chart renderer", "A LinkedIn login session"],
    answer: 1,
    explanation: "FTS5 is SQLite’s full-text index, so keyword search ranks matching roles locally without a remote search service."
  },
  {
    chapter: "Index",
    question: "Why normalize different source cards into a canonical job schema?",
    options: ["To make every job look identical", "To hide salary information", "To keep field names, types and API/export contracts consistent", "To avoid using SQLite indexes"],
    answer: 2,
    explanation: "The canonical schema gives every API response and dataset row the same predictable fields, regardless of how the source labeled them."
  },
  {
    chapter: "Collect",
    question: "Which statement describes the collector’s access boundary?",
    options: ["It logs in with a saved LinkedIn password", "It calls public guest job endpoints and never automate a signed-in session", "It scrapes private messages", "It uses a browser extension with session cookies"],
    answer: 1,
    explanation: "Collection uses public guest endpoints only. The account layer is a local simulation and never contacts LinkedIn."
  },
  {
    chapter: "Collect",
    question: "What should the collector do when a request returns HTTP 429?",
    options: ["Retry immediately in a tight loop", "Ignore the response and switch to authenticated pages", "Pause with randomized pacing and retry with exponential backoff", "Delete the local database"],
    answer: 2,
    explanation: "Randomized delays and bounded exponential backoff on 429/5xx keep collection polite; auth walls trigger a hard stop."
  },
  {
    chapter: "Collect",
    question: "What is a watchlist in Roledex?",
    options: ["A saved job search with keywords, location and filters that can run again", "A blacklist of employers", "A list of banned API keys", "A spreadsheet of employees"],
    answer: 0,
    explanation: "A watchlist stores a saved search. Running it refreshes matches and can emit watchlist.run.completed."
  },
  {
    chapter: "Data",
    question: "Which three export formats are available for the dataset?",
    options: ["Parquet, CSV and JSONL", "DOCX, PPTX and PDF", "PDF, XML and XLS only", "HDF5 and Avro only"],
    answer: 0,
    explanation: "Exports come as typed Parquet for analytics, CSV for spreadsheets and JSONL for line-by-line processing."
  },
  {
    chapter: "Data",
    question: "What does a daily export manifest contain?",
    options: ["Only the export’s marketing copy", "A screenshot of the UI", "Row count, columns and SHA-256 checksums for files", "A copy of the API key"],
    answer: 2,
    explanation: "The manifest records row count, schema and per-file SHA-256 hashes so consumers can verify what they downloaded."
  },
  {
    chapter: "Data",
    question: "Which statement about retention and range deletion is true?",
    options: ["Retention cutoffs are enabled out of the box and immediately delete everything", "Deletion removes jobs but leaves every dependent row untouched", "Cutoffs default to 0 (disabled), and every run or range deletion is recorded in deletion_audit", "Deletion requires sending the database to a third party"],
    answer: 2,
    explanation: "Retention is off by default. When enabled or run manually, it removes dependent rows and files and writes an audit record."
  },
  {
    chapter: "Evidence",
    question: "What does job provenance record?",
    options: ["Only the job’s salary", "Source endpoint/kind, extraction method, observation times and confidence", "The user’s LinkedIn password", "The browser’s screen size"],
    answer: 1,
    explanation: "Provenance explains where a job came from and how it was extracted, with first/last observations and a confidence score."
  },
  {
    chapter: "Evidence",
    question: "A quality snapshot says salary is filled for 30% of active roles. What does that mean?",
    options: ["30% of all jobs on LinkedIn", "30% of the jobs in this local index; it is not a market-wide claim", "30% of API keys are active", "The database is 30% full"],
    answer: 1,
    explanation: "Quality metrics describe this local dataset only. The methodology publishes the scope, sample size and fill definition."
  },
  {
    chapter: "Evidence",
    question: "What is stored in job_events when a refresh changes a job’s salary?",
    options: ["Nothing until the next export", "A field-level changed object with before/after values plus observed timestamp and event type", "A full copy of the LinkedIn profile", "Only the new salary, without history"],
    answer: 1,
    explanation: "job_events are auditable, field-level changes such as created, updated, closed, reopened and recovered, each with observed_at."
  },
  {
    chapter: "Network",
    question: "How does the simulated account layer interact with LinkedIn?",
    options: ["It logs in with saved cookies", "It sends invitations through a private endpoint", "It never contacts LinkedIn; people, posts and messages are deterministic local rows", "It uses OAuth to read inboxes"],
    answer: 2,
    explanation: "The account layer is a deterministic local simulation stored in SQLite. It makes no LinkedIn network calls."
  },
  {
    chapter: "Network",
    question: "How does account safety warm-up scale action caps?",
    options: ["All caps start at maximum on day one", "Caps shrink to zero over time", "Caps scale through 0.25, 0.5, 0.75 and 1.0 over three weeks", "Caps only apply to REST, not MCP"],
    answer: 2,
    explanation: "Warm-up gradually raises daily and weekly limits across three weeks, covering profile views, searches, invitations, messages and posts."
  },
  {
    chapter: "Network",
    question: "What happens when a user sends a connection invitation in the workspace?",
    options: ["A real LinkedIn request is sent", "A local invitation row is created and the UI updates from the simulated account store", "Nothing is stored after the page reloads", "The API key is emailed to the person"],
    answer: 1,
    explanation: "Invitations and messages are persisted in the local simulated account layer so workflows can be tested safely."
  },
  {
    chapter: "Interface & Agents",
    question: "Which authentication methods does the REST API accept?",
    options: ["Only a password in the URL", "Authorization: Bearer or X-Api-Key headers; keys are never accepted in query strings", "LinkedIn cookies only", "No authentication under any configuration"],
    answer: 1,
    explanation: "REST accepts a bearer token or X-Api-Key header. MCP accepts only Authorization: Bearer; keys are never placed in query strings."
  },
  {
    chapter: "Interface & Agents",
    question: "What extra condition do MCP write tools require beyond their scope?",
    options: ["A browser session cookie", "confirm=true after showing the user what will be sent", "An email confirmation", "A second API key"],
    answer: 1,
    explanation: "Write tools require the right scope and confirm=true; without it they return confirmation_required and make no change."
  },
  {
    chapter: "Interface & Agents",
    question: "Which pair of status codes matches an explicitly invalid key and an exhausted key?",
    options: ["401 invalid_key and 402 out_of_credits", "404 not_found and 500 server_error", "200 ok and 204 no_content", "403 forbidden and 429 rate_limited"],
    answer: 0,
    explanation: "Unknown, revoked, expired or disabled keys return 401 invalid_key. A valid key with no credits left returns 402 out_of_credits."
  }
];
