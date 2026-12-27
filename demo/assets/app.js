"use strict";

const $ = (id) => document.getElementById(id);
const $$ = (selector, root = document) => Array.from(root.querySelectorAll(selector));
const PERIODS = { year: "yr", month: "mo", week: "wk", day: "day", hour: "hr" };
const COUNTRY_NAMES = { US: "United States", DE: "Germany", GB: "United Kingdom", CA: "Canada", IN: "India", FR: "France", NL: "Netherlands", AU: "Australia", ES: "Spain", SE: "Sweden", CH: "Switzerland", AT: "Austria", PL: "Poland", BR: "Brazil", SG: "Singapore" };
const KIND_LABELS = { mid_senior: "Mid–senior", entry_level: "Entry level", full_time: "Full-time", part_time: "Part-time", on_site: "On-site", not_applicable: "Not applicable", contract: "Contract", temporary: "Temporary", internship: "Internship", volunteer: "Volunteer" };
const VIEW_META = {
  overview: ["Workspace", "Overview"],
  search: ["Job index", "Jobs"],
  companies: ["Employers", "Companies"],
  watchlists: ["Monitoring", "Watchlists"],
  leads: ["Pipeline", "Leads"],
  account: ["Network", "Account"],
  dataset: ["Data & trust", "Dataset"],
  stats: ["Data & trust", "Insights"],
};

const state = {
  tab: "overview",
  page: 1,
  limit: 20,
  total: 0,
  selectedJobId: null,
  currentJob: null,
  jobsLoaded: false,
  companiesLoaded: false,
  accountLoaded: false,
  selectedCompany: null,
  selectedPerson: null,
  watchlists: [],
  overviewReq: 0,
  atlas: null,
  atlasGraph: null,
  atlasFallback: false,
  atlasPaused: false,
  leadCount: null,
  quality: null,
  stats: null,
  dataset: null,
};

class ApiError extends Error {
  constructor(message, status = 0, code = "") {
    super(message);
    this.name = "ApiError";
    this.status = status;
    this.code = code;
  }
}

function esc(value) {
  return String(value == null ? "" : value)
    .replace(/&/g, "&amp;")
    .replace(/</g, "&lt;")
    .replace(/>/g, "&gt;")
    .replace(/"/g, "&quot;")
    .replace(/'/g, "&#39;");
}

function safeUrl(url) {
  if (!url) return "";
  try {
    const parsed = new URL(url, location.origin);
    return parsed.protocol === "https:" || parsed.protocol === "http:" ? parsed.href : "";
  } catch (err) {
    return "";
  }
}

function safeLogo(url) {
  if (!url) return "";
  return /^https:\/\/media\.licdn\.com\//.test(String(url)) ? String(url) : "";
}

function humanize(value) {
  if (value == null) return "";
  const text = String(value).trim();
  if (!text) return "";
  if (KIND_LABELS[text]) return KIND_LABELS[text];
  return text.replace(/[_-]+/g, " ").replace(/\b\w/g, (ch) => ch.toUpperCase());
}

function countryName(code) {
  if (!code) return "";
  return COUNTRY_NAMES[String(code).toUpperCase()] || code;
}

function initials(name) {
  const parts = String(name || "?").replace(/[^\p{L}\p{N}\s]/gu, " ").trim().split(/\s+/).filter(Boolean);
  if (!parts.length) return "?";
  if (parts.length === 1) return parts[0].slice(0, 2).toUpperCase();
  return (parts[0][0] + parts[1][0]).toUpperCase();
}

function companyLogoHtml(company) {
  const name = company.company_name || company.name || "";
  const logo = safeLogo(company.company_logo_url || company.logo_url || (company.company && company.company.logo_url));
  return '<span class="company-logo" aria-hidden="true"><span class="mono-fallback">' + esc(initials(name)) +
    "</span>" + (logo ? '<img alt="" loading="lazy" referrerpolicy="no-referrer" onload="this.classList.add(\'loaded\')" onerror="this.remove()" src="' + esc(logo) + '">' : "") + "</span>";
}

function apiKey() {
  try { return localStorage.getItem("roledex_key") || ""; } catch (err) { return ""; }
}

let toastTimer = null;
function toast(message, isError = false) {
  const el = $("toast");
  if (!el) return;
  $("toast-text").textContent = message;
  const use = el.querySelector(".toast-icon use");
  if (use) use.setAttribute("href", isError ? "#i-close" : "#i-check");
  el.classList.toggle("error", Boolean(isError));
  el.classList.remove("hidden");
  clearTimeout(toastTimer);
  toastTimer = setTimeout(() => el.classList.add("hidden"), 3800);
}

async function api(path, opts = {}) {
  const headers = Object.assign({ Accept: "application/json" }, opts.headers || {});
  const key = apiKey();
  if (key) headers["x-api-key"] = key;
  if (opts.body && !headers["Content-Type"]) headers["Content-Type"] = "application/json";
  let res;
  try {
    res = await fetch(path, Object.assign({}, opts, { headers }));
  } catch (err) {
    throw new ApiError("Can’t reach the Roledex API. Check that the local server is running.", 0, "network_error");
  }
  const text = await res.text();
  let data = null;
  try { data = text ? JSON.parse(text) : null; } catch (err) { data = text; }
  const remaining = res.headers.get("x-credits-remaining");
  if (remaining != null && $("credits")) $("credits").textContent = remaining + " credits";
  if (!res.ok) {
    let msg = "";
    if (data && data.error) msg = data.error.message || data.error.code || "";
    else if (data && typeof data.detail === "string") msg = data.detail;
    else if (data && Array.isArray(data.detail)) msg = data.detail.map((d) => d.msg || "").join("; ");
    if (!msg) msg = res.status === 401 ? "API key required or invalid." : res.status === 403 ? "This action needs operator permission." : "Request failed (HTTP " + res.status + ").";
    throw new ApiError(msg, res.status, (data && data.error && data.error.code) || "");
  }
  return data;
}

function isAuthError(err) {
  return Boolean(err && (err.status === 401 || err.status === 403));
}

function errorHtml(err, extra = "") {
  if (isAuthError(err)) {
    return '<div class="error-box locked-box"><svg class="icon" aria-hidden="true"><use href="#i-lock"></use></svg><div>' +
      "<strong>Permission needed.</strong> " + esc(err.message) +
      ' <button type="button" class="link-btn" data-open-key>Open API access</button>' + extra + "</div></div>";
  }
  return '<div class="error-box">' + esc(err && err.message ? err.message : "Something went wrong.") + extra + "</div>";
}

function fmtInt(value) {
  if (value == null || value === "") return "—";
  const n = Number(value);
  if (!Number.isFinite(n)) return String(value);
  return new Intl.NumberFormat("en-US").format(n);
}

function fmtCompact(value) {
  if (value == null || value === "") return "—";
  const n = Number(value);
  if (!Number.isFinite(n)) return String(value);
  return new Intl.NumberFormat("en-US", { notation: "compact", maximumFractionDigits: 1 }).format(n);
}

function fmtDecimal(value) {
  if (value == null || value === "") return "—";
  const n = Number(value);
  if (!Number.isFinite(n)) return String(value);
  return n % 1 === 0 ? String(n) : n.toFixed(1);
}

function shortDate(value) {
  if (!value) return "";
  const text = String(value).trim();
  if (/^\d{4}-\d{2}-\d{2}$/.test(text)) {
    const date = new Date(text + "T00:00:00Z");
    if (!Number.isNaN(date.getTime())) return date.toLocaleDateString("en-US", { month: "short", day: "numeric", year: "numeric", timeZone: "UTC" });
  }
  const date = new Date(text);
  if (!Number.isNaN(date.getTime())) {
    return date.toLocaleDateString("en-US", { month: "short", day: "numeric", year: "numeric" });
  }
  return text.replace(/^Posted\s+/i, "");
}

function timeAgo(value) {
  if (!value) return "never";
  const date = new Date(value);
  if (Number.isNaN(date.getTime())) return shortDate(value);
  const secs = Math.max(0, Math.round((Date.now() - date.getTime()) / 1000));
  if (secs < 60) return "just now";
  const mins = Math.round(secs / 60);
  if (mins < 60) return mins + "m ago";
  const hours = Math.round(mins / 60);
  if (hours < 24) return hours + "h ago";
  const days = Math.round(hours / 24);
  if (days < 30) return days + "d ago";
  return shortDate(value);
}

function money(n, currency) {
  if (n == null) return "";
  const num = Number(n);
  if (!Number.isFinite(num)) return "";
  const cur = currency || "USD";
  const abs = Math.abs(num);
  let amount;
  if (abs >= 1000) {
    amount = (num / 1000).toFixed(abs >= 100000 ? 0 : 1).replace(/\.0$/, "") + "k";
  } else {
    amount = String(Math.round(num));
  }
  return cur + " " + amount;
}

function salaryRange(min, max, cur) {
  const lo = min != null ? money(min, cur) : "";
  const hi = max != null ? money(max, cur) : "";
  if (lo && hi && lo !== hi) return lo + "–" + hi;
  return lo || hi;
}

function salaryParts(job) {
  const nested = job.salary && typeof job.salary === "object" ? job.salary : {};
  return {
    min: job.salary_min != null ? job.salary_min : nested.min,
    max: job.salary_max != null ? job.salary_max : nested.max,
    currency: job.salary_currency || nested.currency || "USD",
    period: job.salary_period || nested.period || "year",
    usdMin: job.salary_annual_usd_min,
    usdMax: job.salary_annual_usd_max,
  };
}

function salaryShort(job) {
  const p = salaryParts(job);
  const local = salaryRange(p.min, p.max, p.currency);
  if (local) return local + "/" + (PERIODS[p.period] || p.period || "yr");
  const usd = salaryRange(p.usdMin, p.usdMax, "USD");
  return usd ? usd + "/yr" : "";
}

function salaryText(job) {
  const p = salaryParts(job);
  const local = salaryRange(p.min, p.max, p.currency);
  const usd = salaryRange(p.usdMin, p.usdMax, "USD");
  if (local) {
    let text = local + "/" + (PERIODS[p.period] || p.period || "yr");
    if (p.currency !== "USD" && usd) text += " (≈ " + usd + "/yr)";
    return text;
  }
  return usd ? usd + "/yr" : "";
}

function parseNumberList(value) {
  return String(value || "").split(",").map((v) => v.trim()).filter(Boolean);
}

/* Navigation, theme, auth, health */
function updateTopbar(name) {
  const meta = VIEW_META[name] || VIEW_META.overview;
  $("page-eyebrow").textContent = meta[0];
  $("page-title").textContent = meta[1];
  document.title = "Roledex — " + meta[1];
}

function closeSidebar() {
  const sidebar = $("sidebar");
  if (!sidebar) return;
  sidebar.classList.remove("open");
  document.body.classList.remove("sidebar-open");
  $("sidebar-scrim").hidden = true;
  $("nav-toggle").setAttribute("aria-expanded", "false");
  $("nav-toggle").setAttribute("aria-label", "Open navigation");
}

function openSidebar() {
  $("sidebar").classList.add("open");
  document.body.classList.add("sidebar-open");
  $("sidebar-scrim").hidden = false;
  $("nav-toggle").setAttribute("aria-expanded", "true");
  $("nav-toggle").setAttribute("aria-label", "Close navigation");
}

function switchTab(name, opts = {}) {
  if (!VIEW_META[name]) name = "overview";
  const previousTab = state.tab;
  if (name !== "companies") {
    const companyLayout = document.querySelector(".split-layout.company-detail-open");
    if (companyLayout) companyLayout.classList.remove("company-detail-open");
  }
  state.tab = name;
  $$(".tab").forEach((btn) => {
    const active = btn.dataset.tab === name;
    btn.classList.toggle("active", active);
    if (active) btn.setAttribute("aria-current", "page");
    else btn.removeAttribute("aria-current");
  });
  $$(".view").forEach((view) => view.classList.toggle("active", view.id === "view-" + name));
  if (previousTab !== name) {
    const layout = document.querySelector(".jobs-layout");
    if (layout) layout.classList.remove("detail-open");
  }
  updateTopbar(name);
  closeSidebar();
  window.scrollTo({ top: 0, left: 0, behavior: "instant" });
  if (opts.updateHash !== false) {
    try { history.replaceState(null, "", "#" + name); } catch (err) { /* ignore */ }
  }
  if (opts.load !== false) ensureLoader(name);
}

function ensureLoader(name) {
  if (name === "overview") { loadOverview(); return; }
  if (name === "search") {
    if (!state.jobsLoaded) runSearch(1);
    return;
  }
  if (name === "companies") {
    if (!state.companiesLoaded) loadCompanies();
    return;
  }
  if (name === "watchlists") { loadWatchlists(); return; }
  if (name === "leads") { loadLeads(); return; }
  if (name === "account") {
    if (!state.accountLoaded) { state.accountLoaded = true; loadAccount(); }
    return;
  }
  if (name === "dataset") { loadDataset(); return; }
  if (name === "stats") { loadStats(); loadGovernance(); return; }
}

function refreshCurrentView() {
  const name = state.tab;
  if (name === "overview") loadOverview();
  else if (name === "search") { state.jobsLoaded = false; runSearch(state.page || 1); }
  else if (name === "companies") { state.companiesLoaded = false; loadCompanies(); }
  else if (name === "watchlists") loadWatchlists();
  else if (name === "leads") loadLeads();
  else if (name === "account") loadAccount();
  else if (name === "dataset") loadDataset();
  else if (name === "stats") { loadStats(); loadGovernance(); }
}

function applyTheme(theme) {
  const value = theme === "light" ? "light" : "dark";
  document.documentElement.dataset.theme = value;
  try { localStorage.setItem("roledex_theme", value); } catch (err) { /* ignore */ }
  const btn = $("theme-toggle");
  if (btn) {
    const use = btn.querySelector("use");
    if (use) use.setAttribute("href", value === "light" ? "#i-moon" : "#i-sun");
    const label = value === "light" ? "Switch to dark theme" : "Switch to light theme";
    btn.setAttribute("aria-label", label);
    btn.title = label;
  }
  const meta = document.querySelector('meta[name="theme-color"]');
  if (meta) meta.setAttribute("content", value === "light" ? "#f3f1ea" : "#070a0e");
}

function toggleTheme() {
  applyTheme(document.documentElement.dataset.theme === "light" ? "dark" : "light");
}

function openKeyDialog() {
  const dialog = $("key-dialog");
  if (!dialog) return;
  $("api-key").value = apiKey();
  $("api-key").type = "password";
  $("key-toggle").textContent = "Show";
  if (typeof dialog.showModal === "function") {
    if (!dialog.open) dialog.showModal();
  } else {
    dialog.setAttribute("open", "");
  }
  setTimeout(() => $("api-key").focus(), 30);
}

function closeKeyDialog() {
  const dialog = $("key-dialog");
  if (!dialog) return;
  if (typeof dialog.close === "function") { if (dialog.open) dialog.close(); }
  else dialog.removeAttribute("open");
}

function saveKeyFromForm(event) {
  event.preventDefault();
  const value = $("api-key").value.trim();
  try {
    if (value) localStorage.setItem("roledex_key", value);
    else localStorage.removeItem("roledex_key");
  } catch (err) { /* ignore */ }
  closeKeyDialog();
  toast(value ? "API key saved for this browser" : "API key cleared");
  checkHealth();
  refreshCurrentView();
}

async function checkHealth() {
  const dot = $("health");
  const label = $("local-health-text");
  if (!dot) return;
  try {
    const res = await fetch("/health", { headers: { Accept: "application/json" } });
    if (!res.ok) throw new Error("HTTP " + res.status);
    const data = await res.json();
    dot.className = "status-dot ok";
    dot.title = "API healthy" + (data.jobs != null ? " · " + fmtInt(data.jobs) + " jobs" : "");
    dot.setAttribute("aria-label", dot.title);
    if (label) label.textContent = "Index healthy" + (data.jobs != null ? " · " + fmtInt(data.jobs) + " roles" : "");
  } catch (err) {
    dot.className = "status-dot err";
    dot.title = "API unreachable";
    dot.setAttribute("aria-label", dot.title);
    if (label) label.textContent = "API unreachable";
  }
}

/* Overview */
function kpiCard(opts) {
  const icon = opts.icon ? '<svg class="icon" aria-hidden="true"><use href="#' + opts.icon + '"></use></svg>' : "";
  return '<article class="kpi-card' + (opts.accent ? " accent" : "") + '">' +
    (opts.spark ? '<span class="kpi-spark" aria-hidden="true"><svg class="icon"><use href="#' + opts.spark + '"></use></svg></span>' : "") +
    '<span class="kpi-label">' + icon + esc(opts.label) + "</span>" +
    '<strong class="kpi-value">' + opts.value + "</strong>" +
    '<span class="kpi-delta">' + opts.sub + "</span></article>";
}

function qualityAverage(fill) {
  const values = Object.values(fill || {}).map(Number).filter((v) => Number.isFinite(v));
  if (!values.length) return 0;
  return values.reduce((a, b) => a + b, 0) / values.length;
}

function qualityRingHtml(percent, label) {
  const pct = Math.max(0, Math.min(100, Number(percent) || 0));
  const radius = 52;
  const circumference = 2 * Math.PI * radius;
  const offset = circumference * (1 - pct / 100);
  return '<div class="quality-ring">' +
    '<svg viewBox="0 0 120 120" aria-hidden="true">' +
    '<circle class="ring-track" cx="60" cy="60" r="' + radius + '"></circle>' +
    '<circle class="ring-fill" cx="60" cy="60" r="' + radius + '" stroke-dasharray="' + circumference.toFixed(1) + '" stroke-dashoffset="' + offset.toFixed(1) + '"></circle>' +
    "</svg>" +
    '<div class="quality-ring-label"><strong>' + Math.round(pct) + '%</strong><span>' + esc(label || "avg fill") + "</span></div></div>";
}

function qualityBlock(q, opts = {}) {
  if (!q || !q.latest) return '<p class="muted">No quality snapshot has been recorded yet.</p>';
  const latest = q.latest;
  const avg = qualityAverage(latest.fill);
  const facts = [
    ["Snapshot", shortDate(latest.day) || "—"],
    ["Sample size", fmtInt(latest.sample_size != null ? latest.sample_size : latest.total_jobs) + " jobs"],
    ["Skills filled", fmtDecimal((latest.fill || {}).skills) + "%"],
    ["Salary filled", fmtDecimal((latest.fill || {}).salary_min) + "%"],
    ["Seniority filled", fmtDecimal((latest.fill || {}).seniority) + "%"],
  ];
  return '<div class="' + (opts.wrapClass || "quality-wrap") + '">' + qualityRingHtml(avg, "field fill") +
    '<div class="quality-facts">' + facts.map(([k, v]) => "<div><span>" + esc(k) + "</span><span>" + esc(v) + "</span></div>").join("") + "</div></div>" +
    '<p class="panel-sub" style="margin-top:14px">Completeness of this local index only — not an external market benchmark.</p>';
}

function renderOverviewKpis(s) {
  const wrap = $("overview-kpis");
  wrap.setAttribute("aria-busy", "false");
  const countries = (s.by_country || []).map((c) => countryName(c.country_code) + " " + fmtCompact(c.jobs)).join(" · ");
  wrap.innerHTML = [
    kpiCard({ label: "Active roles", icon: "i-briefcase", value: fmtInt(s.active_jobs), accent: true, spark: "i-spark", sub: '<span class="pill good">+' + fmtInt(s.new_jobs_7d) + " in 7d</span> in the active index" }),
    kpiCard({ label: "Employers", icon: "i-building", value: fmtInt(s.companies), sub: esc((s.by_country || []).length + " tracked markets" + (countries ? " · " + countries : "")) }),
    kpiCard({ label: "Salary disclosed", icon: "i-money", value: fmtInt(s.active_with_salary), sub: '<span class="pill sky">' + fmtDecimal(s.salary_share) + "%</span> of active roles show pay" }),
    kpiCard({ label: "Roles indexed", icon: "i-database", value: fmtInt(s.total_jobs), sub: esc(fmtInt(s.new_jobs_24h) + " new in 24h · " + fmtInt(s.closed_jobs_7d) + " closed in 7d") }),
  ].join("");
}

function barRows(rows, opts = {}) {
  if (!rows || !rows.length) return '<p class="muted">No data available yet.</p>';
  const max = Math.max(1, ...rows.map((r) => Number(r.value) || 0));
  return rows.map((r) => {
    const pct = Math.max(0, Math.min(100, (100 * (Number(r.value) || 0)) / max));
    const tag = opts.clickable ? "button" : "div";
    const attrs = opts.clickable
      ? ' type="button" class="bar-row' + (opts.tone ? " " + opts.tone : "") + '" data-skill="' + esc(r.rawLabel || r.label) + '" title="Filter jobs by ' + esc(r.rawLabel || r.label) + '"'
      : ' class="bar-row' + (opts.tone ? " " + opts.tone : "") + '"';
    return '<' + tag + attrs + '><span class="label" title="' + esc(r.label) + '">' + esc(r.label) + "</span>" +
      '<span class="bar-track"><span class="bar-fill" style="width:' + pct.toFixed(1) + '%"></span></span>' +
      '<span class="num">' + esc(opts.format ? opts.format(r.value) : fmtInt(r.value)) + "</span></" + tag + ">";
  }).join("");
}

function renderOverviewSkills(s) {
  const rows = (s.top_skills || []).slice(0, 10).map((r) => ({ label: r.skill, rawLabel: r.skill, value: r.jobs }));
  $("overview-skills").innerHTML = barRows(rows, { clickable: true });
  $("overview-skills").classList.add("bar-list", "clickable");
}

function renderOverviewJobs(res) {
  const rows = (res && res.data) || [];
  if (!rows.length) {
    $("overview-jobs").innerHTML = '<p class="muted">No active roles yet. Run a watchlist or load the job index.</p>';
    return;
  }
  $("overview-jobs").innerHTML = rows.slice(0, 4).map((job) => {
    const sal = salaryShort(job);
    const place = [job.location || job.city, countryName(job.country_code)].filter(Boolean).join(", ");
    return '<button type="button" class="recent-job" data-job-id="' + esc(job.job_id) + '">' +
      '<span class="recent-job-title">' + esc(job.title || "(untitled role)") + "</span>" +
      '<span class="recent-job-co">' + esc([job.company_name || "Unknown company", place].filter(Boolean).join(" · ")) + "</span>" +
      '<span class="recent-job-side"><span>' + esc(shortDate(job.posted_at || job.first_seen_at) || "Recently") + "</span>" +
      (sal ? '<span class="sal">' + esc(sal) + "</span>" : "") + "</span></button>";
  }).join("");
}

function renderOverviewActivity(s, status, watchData, leadData) {
  const rows = [];
  const isOk = !status || status.status === "ok";
  rows.push({
    icon: isOk ? "i-shield" : "i-close",
    title: isOk ? "Local index online" : "Index status needs attention",
    sub: status && status.database ? fmtInt(status.database.active_jobs) + " active roles · " + fmtInt(status.database.companies) + " employers" : fmtInt(s.active_jobs) + " active roles · " + fmtInt(s.companies) + " employers",
  });
  if (status && status.scheduler) {
    rows.push({
      icon: "i-clock",
      title: status.scheduler.running ? "Scheduler running" : "Scheduler idle",
      sub: status.scheduler.collect_interval_minutes ? "Collection interval every " + status.scheduler.collect_interval_minutes + " minutes" : "Manual watchlist runs only",
    });
  }
  const run = (status && status.last_run) || s.last_run;
  if (run) {
    const bits = [];
    if (run.cards != null) bits.push(fmtInt(run.cards) + " cards");
    if (run.new_jobs != null) bits.push(fmtInt(run.new_jobs) + " new");
    if (run.updated_jobs != null) bits.push(fmtInt(run.updated_jobs) + " updated");
    rows.push({
      icon: "i-refresh",
      title: "Last collection run" + (run.id != null ? " #" + run.id : ""),
      sub: bits.join(" · ") + (run.finished_at ? " · " + timeAgo(run.finished_at) : ""),
    });
  }
  const watchItems = (watchData && watchData.data) || [];
  if (watchItems.length) {
    const active = watchItems.filter((w) => w.active).length;
    rows.push({
      icon: "i-radar",
      title: active + " of " + watchItems.length + " watchlists active",
      sub: watchItems.slice(0, 3).map((w) => w.name).join(" · "),
    });
  } else if (watchData) {
    rows.push({ icon: "i-radar", title: "No watchlists yet", sub: "Create a saved search to monitor new roles automatically." });
  }
  const dataset = status && status.dataset;
  if (dataset) {
    rows.push({ icon: "i-database", title: fmtInt(dataset.days) + " daily export snapshots", sub: "Latest " + (dataset.latest_day || "—") + (dataset.latest_rows != null ? " · " + fmtInt(dataset.latest_rows) + " rows" : "") });
  }
  const leadTotal = leadData && leadData.total != null ? leadData.total : state.leadCount;
  const overview = [
    ["Leads saved", leadTotal != null ? fmtInt(leadTotal) : "—"],
    ["Salary records", fmtInt(s.active_with_salary)],
    ["New in 7 days", fmtInt(s.new_jobs_7d)],
    ["Watchlists", watchItems.length ? String(watchItems.length) : "—"],
  ];
  $("overview-activity").innerHTML =
    '<div class="activity-list">' + rows.map((row) =>
      '<div class="activity-row"><span class="activity-icon"><svg class="icon" aria-hidden="true"><use href="#' + row.icon + '"></use></svg></span><div><strong>' + esc(row.title) + "</strong><span>" + esc(row.sub) + "</span></div></div>"
    ).join("") + "</div>" +
    '<div class="activity-overview">' + overview.map(([k, v]) => '<div class="mini-stat"><span>' + esc(k) + "</span><b>" + esc(v) + "</b></div>").join("") + "</div>";
}

function setLeadBadge(total) {
  if (total == null) return;
  state.leadCount = Number(total) || 0;
  const el = $("nav-lead-count");
  if (!el) return;
  el.hidden = state.leadCount <= 0;
  el.textContent = fmtCompact(state.leadCount);
}

function renderOverviewFailure(err) {
  $("overview-kpis").setAttribute("aria-busy", "false");
  $("overview-kpis").innerHTML = errorHtml(err);
  $("overview-skills").innerHTML = errorHtml(err);
  $("overview-activity").innerHTML = errorHtml(err);
  $("overview-jobs").innerHTML = errorHtml(err);
  $("atlas-summary").innerHTML = "";
  $("atlas-loader").classList.add("hidden");
  $("atlas-toolbar").setAttribute("hidden", "");
  $("atlas-selection").innerHTML = '<span class="muted">The Atlas needs the local API to load live nodes.</span>';
  $("atlas-table").innerHTML = errorHtml(err);
  const fallback = $("atlas-fallback");
  fallback.hidden = false;
  fallback.innerHTML = '<p class="muted" style="max-width:260px;text-align:center">' + esc(err.message || "Market Atlas unavailable.") + "</p>";
}

async function loadOverview() {
  const seq = ++state.overviewReq;
  const requests = [
    api("/v1/stats"),
    api("/v1/quality?history_limit=1"),
    api("/v1/jobs?limit=4&sort=newest"),
    api("/v1/watchlists"),
    api("/v1/status"),
    api("/v1/leads?limit=1"),
  ];
  const results = await Promise.allSettled(requests);
  if (seq !== state.overviewReq) return;
  const [statsR, qualityR, jobsR, watchR, statusR, leadR] = results;
  if (leadR.status === "fulfilled" && leadR.value) setLeadBadge(leadR.value.total);
  if (statsR.status === "rejected") {
    renderOverviewFailure(statsR.reason);
    if (qualityR.status === "fulfilled") $("overview-quality").innerHTML = qualityBlock(qualityR.value);
    else $("overview-quality").innerHTML = errorHtml(qualityR.reason);
    return;
  }
  const s = statsR.value;
  state.stats = s;
  renderOverviewKpis(s);
  renderOverviewSkills(s);
  const status = statusR.status === "fulfilled" ? statusR.value : null;
  const watches = watchR.status === "fulfilled" ? watchR.value : null;
  renderOverviewActivity(s, status, watches, leadR.status === "fulfilled" ? leadR.value : null);
  if (jobsR.status === "fulfilled") renderOverviewJobs(jobsR.value);
  else $("overview-jobs").innerHTML = errorHtml(jobsR.reason);
  if (qualityR.status === "fulfilled") {
    state.quality = qualityR.value;
    $("overview-quality").innerHTML = qualityBlock(qualityR.value);
  } else {
    $("overview-quality").innerHTML = errorHtml(qualityR.reason);
  }
  initAtlas(s, seq);
}

/* Market Atlas graph and interactions */
function slugify(value) {
  return String(value || "").toLowerCase().replace(/[^a-z0-9]+/g, "-").replace(/^-+|-+$/g, "") || "node";
}

function normCompanyName(value) {
  return String(value || "").toLowerCase()
    .replace(/\b(inc|llc|ltd|gmbh|corp|corporation|co|limited)\b\.?/g, " ")
    .replace(/[^a-z0-9]+/g, " ").trim();
}

function seeded(index, salt) {
  const x = Math.sin((index + 1) * 12.9898 + salt * 78.233) * 43758.5453;
  return x - Math.floor(x);
}

function r3(value) { return Math.round(value * 1000) / 1000; }

function buildAtlasGraph(stats, jobs) {
  const marketRows = (stats.by_country || []).slice(0, 4);
  const center = {
    id: "atlas-center", kind: "center", label: "Roledex Index", value: Number(stats.active_jobs) || 0,
    x: 0, y: 0, z: 0, subtitle: fmtInt(stats.active_jobs) + " active roles across " + fmtInt(stats.companies) + " employers",
  };
  const markets = marketRows.map((row, index) => ({
    id: "market:" + row.country_code, kind: "market", label: countryName(row.country_code),
    code: row.country_code, value: Number(row.jobs) || 0,
    subtitle: fmtInt(row.jobs) + " active roles in " + countryName(row.country_code),
    angle: (index / Math.max(1, marketRows.length)) * Math.PI * 2 - Math.PI / 2,
  }));
  const marketOrbit = 3.2;
  markets.forEach((market) => {
    market.x = r3(Math.cos(market.angle) * marketOrbit);
    market.z = r3(Math.sin(market.angle) * marketOrbit);
    market.y = 0;
  });
  const marketByCode = new Map(markets.map((m) => [m.code, m]));

  const skillNodes = (stats.top_skills || []).slice(0, 16).map((row, index) => ({
    id: "skill:" + slugify(row.skill), kind: "skill", label: row.skill,
    value: Number(row.jobs) || 0, sampled: 0, index,
    subtitle: fmtInt(row.jobs) + " roles list " + row.skill,
  }));
  const skillByLower = new Map(skillNodes.map((s) => [s.label.toLowerCase(), s]));

  const sampleSkillCounts = new Map();
  jobs.forEach((job) => {
    new Set((job.skills || []).map((s) => String(s).toLowerCase())).forEach((key) => {
      if (skillByLower.has(key)) sampleSkillCounts.set(key, (sampleSkillCounts.get(key) || 0) + 1);
    });
  });
  skillNodes.forEach((s) => { s.sampled = sampleSkillCounts.get(s.label.toLowerCase()) || 0; });

  const edges = [];
  markets.forEach((market) => {
    edges.push({ source: center.id, target: market.id, kind: "market", weight: market.value });
  });

  const companies = [];
  (stats.top_companies || []).slice(0, 10).forEach((row) => {
    const target = normCompanyName(row.company_name);
    if (!target) return;
    let matched = jobs.filter((job) => normCompanyName(job.company_name) === target);
    if (!matched.length) {
      matched = jobs.filter((job) => {
        const other = normCompanyName(job.company_name);
        return other && (other.includes(target) || target.includes(other)) && Math.min(other.length, target.length) >= 4;
      });
    }
    const countryCounts = new Map();
    matched.forEach((job) => {
      if (job.country_code && marketByCode.has(job.country_code)) {
        countryCounts.set(job.country_code, (countryCounts.get(job.country_code) || 0) + 1);
      }
    });
    const primaryCode = Array.from(countryCounts.entries()).sort((a, b) => b[1] - a[1])[0]?.[0] || null;
    const companySkills = new Map();
    matched.forEach((job) => {
      new Set((job.skills || []).map((s) => String(s).toLowerCase())).forEach((key) => {
        if (skillByLower.has(key)) companySkills.set(key, (companySkills.get(key) || 0) + 1);
      });
    });
    const topSkillKeys = Array.from(companySkills.entries()).sort((a, b) => b[1] - a[1] || a[0].localeCompare(b[0])).slice(0, 3).map(([key]) => key);
    const node = {
      id: "company:" + slugify(row.company_slug || row.company_name), kind: "company", label: row.company_name,
      value: Number(row.jobs) || matched.length, sampled: matched.length, identifier: row.company_slug || row.company_name,
      marketId: primaryCode ? "market:" + primaryCode : null, marketCode: primaryCode,
      skills: topSkillKeys.map((key) => skillByLower.get(key).label),
      subtitle: fmtInt(row.jobs) + " roles in index · " + matched.length + " in graph sample",
    };
    companies.push(node);
    if (node.marketId) {
      edges.push({ source: node.marketId, target: node.id, kind: "market-company", weight: Math.max(1, matched.length) });
    }
    topSkillKeys.forEach((key) => {
      edges.push({ source: node.id, target: skillByLower.get(key).id, kind: "company-skill", weight: companySkills.get(key) || 1 });
    });
  });

  const points = jobs.map((job, index) => {
    const code = job.country_code && marketByCode.has(job.country_code) ? job.country_code : null;
    return {
      id: "point:" + job.job_id + ":" + index, kind: "point", label: job.title || "(untitled role)",
      subtitle: [job.company_name || "Unknown company", job.location || job.city, salaryShort(job)].filter(Boolean).join(" · "),
      jobId: job.job_id, code, value: 1,
    };
  });

  const nodes = [center, ...markets, ...companies, ...skillNodes, ...points];
  const byId = new Map(nodes.map((n) => [n.id, n]));

  const groups = new Map(markets.map((m) => [m.id, []]));
  const ungrouped = [];
  companies.forEach((company) => {
    if (company.marketId && groups.has(company.marketId)) groups.get(company.marketId).push(company);
    else ungrouped.push(company);
  });
  groups.forEach((list, marketId) => {
    const market = byId.get(marketId);
    list.sort((a, b) => b.sampled - a.sampled || a.label.localeCompare(b.label));
    const span = Math.min(2.25, Math.max(0.78, list.length * 0.56));
    list.forEach((company, index) => {
      const angle = market.angle + ((index + 0.5) / list.length - 0.5) * span;
      const radius = 6.35 + (index % 2) * 0.48;
      company.x = r3(Math.cos(angle) * radius);
      company.z = r3(Math.sin(angle) * radius);
      company.y = r3((index % 2 ? -0.5 : 0.5) + (index % 3 - 1) * 0.16);
      company.angle = angle;
    });
  });
  ungrouped.forEach((company, index) => {
    const angle = (index / Math.max(1, ungrouped.length)) * Math.PI * 2 + 0.4;
    company.x = r3(Math.cos(angle) * 6.4);
    company.z = r3(Math.sin(angle) * 6.4);
    company.y = r3((index % 2 ? -0.55 : 0.55));
    company.angle = angle;
  });

  const skillRadius = 9.25;
  skillNodes.forEach((node, index) => {
    const angle = (index / Math.max(1, skillNodes.length)) * Math.PI * 2 + 0.16;
    node.x = r3(Math.cos(angle) * skillRadius);
    node.z = r3(Math.sin(angle) * skillRadius);
    node.y = r3(Math.sin(index * 1.9) * 1.35);
    node.angle = angle;
  });

  points.forEach((point, index) => {
    const market = point.code ? marketByCode.get(point.code) : null;
    const r1 = seeded(index, 1), r2 = seeded(index, 2), r3v = seeded(index, 3);
    const angle = market ? market.angle + (r1 - 0.5) * 1.55 : (index / Math.max(1, points.length)) * Math.PI * 2 + r1 * 0.35;
    const radius = 4.35 + r2 * 3.35;
    point.x = r3(Math.cos(angle) * radius);
    point.z = r3(Math.sin(angle) * radius);
    point.y = r3((r3v - 0.5) * 2.6);
  });

  return {
    center, markets, companies, skills: skillNodes, points, nodes, edges, byId, stats,
    sampleSize: jobs.length, selectedId: center.id, sampleNote: "",
  };
}

function renderAtlasMeta(graph) {
  const s = graph.stats;
  $("atlas-summary").innerHTML = [
    '<span class="pill good">' + fmtInt(s.active_jobs) + " active roles</span>",
    '<span class="pill sky">' + graph.markets.length + " market" + (graph.markets.length === 1 ? "" : "s") + "</span>",
    '<span class="pill">' + graph.companies.length + " employers mapped</span>",
    '<span class="pill">' + fmtInt(graph.sampleSize) + " roles sampled</span>",
    graph.sampleNote ? '<span class="pill warn">Partial sample</span>' : "",
  ].join("");

  const nodeButtons = [...graph.markets, ...graph.companies, ...graph.skills].map((node) =>
    '<button type="button" class="atlas-node-btn" data-atlas-node="' + esc(node.id) + '" aria-pressed="false" title="' +
    esc(node.subtitle || node.label) + '"><i aria-hidden="true"></i>' + esc(node.label) + "</button>"
  ).join("");
  $("atlas-node-list").innerHTML = nodeButtons;

  const rows = [graph.center, ...graph.markets, ...graph.companies, ...graph.skills].map((node) => {
    let signal = fmtInt(node.value) + " active roles";
    if (node.kind === "center") signal = fmtInt(node.value) + " active roles across the index";
    else if (node.kind === "company") signal = fmtInt(node.value) + " roles in index · " + node.sampled + " in graph sample";
    else if (node.kind === "skill") signal = fmtInt(node.value) + " roles list this skill · " + node.sampled + " in graph sample";
    return "<tr><td>" + esc(humanize(node.kind === "center" ? "index" : node.kind)) + "</td><td><strong>" + esc(node.label) + "</strong></td><td>" + esc(signal) + "</td></tr>";
  }).join("");
  $("atlas-table").innerHTML =
    '<table class="data-table"><caption class="sr-only">Market Atlas nodes built from the live index totals and ' + graph.sampleSize + ' sampled roles' +
    (graph.sampleNote ? ". " + graph.sampleNote : "") + '</caption><thead><tr><th>Type</th><th>Node</th><th>Data signal</th></tr></thead><tbody>' +
    rows + "</tbody></table>";
}

function showAtlasTooltip(node, clientX, clientY) {
  const tip = $("atlas-tooltip");
  if (!node) { tip.hidden = true; return; }
  const stage = $("atlas-stage").getBoundingClientRect();
  tip.innerHTML = "<strong>" + esc(node.label) + "</strong><span>" + esc(node.subtitle || "") + "</span>";
  tip.hidden = false;
  const tw = tip.offsetWidth || 220, th = tip.offsetHeight || 52;
  let left = clientX - stage.left + 14;
  let top = clientY - stage.top - th - 12;
  if (left + tw > stage.width - 8) left = stage.width - tw - 8;
  if (left < 8) left = 8;
  if (top < 8) top = clientY - stage.top + 16;
  if (top + th > stage.height - 8) top = stage.height - th - 8;
  tip.style.left = Math.max(8, left) + "px";
  tip.style.top = Math.max(8, top) + "px";
}

function selectAtlasNode(nodeId, opts = {}) {
  const graph = state.atlasGraph;
  if (!graph) return;
  const node = graph.byId.get(nodeId);
  if (!node) return;
  graph.selectedId = node.id;
  $$(".atlas-node-btn").forEach((btn) => {
    const active = btn.dataset.atlasNode === node.id;
    btn.classList.toggle("active", active);
    btn.setAttribute("aria-pressed", active ? "true" : "false");
  });
  if (state.atlas && !opts.fromScene) {
    try { state.atlas.select(node.id); } catch (err) { /* ignore */ }
  }
  let kicker = "Live index";
  let copy = "";
  let action = "";
  if (node.kind === "center") {
    kicker = "Live index";
    copy = fmtInt(node.value) + " active roles indexed across " + fmtInt(graph.stats.companies) + " employers. Choose a market, employer or skill node to explore the roles behind it.";
    action = '<button type="button" class="btn btn-primary btn-sm" data-atlas-action="jobs">Explore roles</button>';
  } else if (node.kind === "market") {
    kicker = "Market node";
    copy = node.subtitle + ". The graph links this market to sampled employers and their most requested skills.";
    action = '<button type="button" class="btn btn-primary btn-sm" data-atlas-action="market" data-value="' + esc(node.code) + '">View ' + esc(node.label) + " roles</button>";
  } else if (node.kind === "company") {
    kicker = "Employer node";
    copy = node.subtitle + (node.skills && node.skills.length ? ". Linked skills: " + node.skills.join(", ") + "." : ". No skill link appeared in the graph sample.");
    action = '<button type="button" class="btn btn-secondary btn-sm" data-atlas-action="company" data-value="' + esc(node.identifier) + '">Open company</button>';
  } else if (node.kind === "skill") {
    kicker = "Skill node";
    copy = node.subtitle + "; " + node.sampled + " of the " + graph.sampleSize + " sampled roles reference it. Edges show employers requesting it in the sample.";
    action = '<button type="button" class="btn btn-primary btn-sm" data-atlas-action="skill" data-value="' + esc(node.label) + '">Show matching roles</button>';
  } else {
    kicker = "Sampled role";
    copy = node.subtitle || "Sampled job in the active index.";
    action = '<button type="button" class="btn btn-secondary btn-sm" data-atlas-action="job" data-value="' + esc(node.jobId) + '">Inspect role</button>';
  }
  $("atlas-selection").innerHTML = '<span class="sel-kicker">' + esc(kicker) + '</span><div class="sel-row"><div><strong>' +
    esc(node.label) + "</strong><div>" + esc(copy) + "</div></div>" + action + "</div>";
}

function updateAtlasPauseButton() {
  const btn = $("atlas-pause");
  if (!btn) return;
  btn.setAttribute("aria-pressed", state.atlasPaused ? "true" : "false");
  btn.setAttribute("aria-label", state.atlasPaused ? "Resume rotation" : "Pause rotation");
  const use = btn.querySelector("use");
  if (use) use.setAttribute("href", state.atlasPaused ? "#i-play" : "#i-pause");
  const span = btn.querySelector("span");
  if (span) span.textContent = state.atlasPaused ? "Resume" : "Pause";
}

function resetJobFilters() {
  ["f-q", "f-company", "f-skills"].forEach((id) => { if ($(id)) $(id).value = ""; });
  ["f-country", "f-workplace", "f-seniority", "f-employment", "f-posted", "f-sort"].forEach((id) => {
    const el = $(id);
    if (el) el.value = id === "f-sort" ? "relevance" : "";
  });
  ["f-salary", "f-closed"].forEach((id) => { const el = $(id); if (el) el.checked = false; });
}

function applyJobQuickFilter(filter) {
  resetJobFilters();
  if (filter.country) $("f-country").value = filter.country;
  if (filter.skill) $("f-skills").value = filter.skill;
  switchTab("search", { load: false });
  runSearch(1);
}

function renderAtlasFallback(graph, note) {
  const W = 640, H = 460;
  const project = (node) => ({
    x: 320 + node.x * 24,
    y: 235 + node.z * 15 - node.y * 22,
  });
  const byId = graph.byId;
  const edgeColor = { market: "rgba(200,242,93,.45)", "market-company": "rgba(115,185,255,.34)", "company-skill": "rgba(245,195,107,.28)" };
  const lines = graph.edges.map((edge) => {
    const a = byId.get(edge.source), b = byId.get(edge.target);
    if (!a || !b) return "";
    const pa = project(a), pb = project(b);
    return '<line x1="' + pa.x.toFixed(1) + '" y1="' + pa.y.toFixed(1) + '" x2="' + pb.x.toFixed(1) + '" y2="' + pb.y.toFixed(1) +
      '" stroke="' + (edgeColor[edge.kind] || "rgba(255,255,255,.2)") + '" stroke-width="' + (edge.kind === "market" ? 1.8 : 1) + '"/>';
  }).join("");
  const points = graph.points.map((p) => {
    const pos = project(p);
    return '<circle cx="' + pos.x.toFixed(1) + '" cy="' + pos.y.toFixed(1) + '" r="1.5" fill="#aebdca" opacity=".55"><title>' + esc(p.label + " — " + p.subtitle) + "</title></circle>";
  }).join("");
  const skillCircles = graph.skills.map((s) => {
    const pos = project(s);
    return '<circle cx="' + pos.x.toFixed(1) + '" cy="' + pos.y.toFixed(1) + '" r="' + (3.2 + Math.min(2, s.sampled / 18)).toFixed(1) + '" fill="#f5c36b" opacity=".88"><title>' + esc(s.label + " — " + s.subtitle) + "</title></circle>";
  }).join("");
  const companies = graph.companies.map((c) => {
    const pos = project(c);
    const lx = Math.max(46, Math.min(W - 46, pos.x));
    const ly = Math.max(11, Math.min(H - 7, pos.y - 7));
    return '<circle cx="' + pos.x.toFixed(1) + '" cy="' + pos.y.toFixed(1) + '" r="' + (4.2 + Math.min(2.2, c.sampled * 0.8)).toFixed(1) + '" fill="#73b9ff" stroke="rgba(255,255,255,.5)" stroke-width=".7"><title>' + esc(c.label + " — " + c.subtitle) + "</title></circle>" +
      '<text x="' + lx.toFixed(1) + '" y="' + ly.toFixed(1) + '" text-anchor="middle" font-size="8.5" font-weight="600" fill="#dce7ed">' + esc(c.label.length > 22 ? c.label.slice(0, 20) + "…" : c.label) + "</text>";
  }).join("");
  const markets = graph.markets.map((m) => {
    const pos = project(m);
    const lx = Math.max(42, Math.min(W - 42, pos.x));
    const ly = pos.y > 330 ? pos.y - 14 : pos.y + 23;
    return '<circle cx="' + pos.x.toFixed(1) + '" cy="' + pos.y.toFixed(1) + '" r="' + (6.5 + Math.min(2, m.value / 80)).toFixed(1) + '" fill="#c8f25d" stroke="rgba(255,255,255,.7)" stroke-width="1"><title>' + esc(m.label + " — " + m.subtitle) + "</title></circle>" +
      '<text x="' + lx.toFixed(1) + '" y="' + ly.toFixed(1) + '" text-anchor="middle" font-size="10.5" font-weight="750" fill="#eef4f7">' + esc(m.label) + "</text>";
  }).join("");
  const c = project(graph.center);
  const svg = '<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 ' + W + " " + H + '" role="img" aria-label="Static Market Atlas map: ' +
    esc(graph.markets.length + " markets, " + graph.companies.length + " employers, " + graph.skills.length + " skills and " + graph.sampleSize + " sampled roles") + '">' +
    lines + points + skillCircles + companies + markets +
    '<circle cx="' + c.x + '" cy="' + c.y + '" r="9" fill="#eef4f7" stroke="#c8f25d" stroke-width="2.4"/>' +
    '<text x="' + c.x + '" y="' + (c.y + 23) + '" text-anchor="middle" font-size="10" font-weight="800" fill="#eef4f7">Roledex Index</text></svg>';
  $("atlas-fallback").innerHTML = '<div class="atlas-fallback-note">' + esc(note) + "</div>" + svg;
}

function useAtlasFallback(graph, note) {
  if (state.atlas) {
    try { state.atlas.dispose(); } catch (err) { /* ignore */ }
    state.atlas = null;
  }
  state.atlasFallback = true;
  $("atlas-canvas").hidden = true;
  const fallback = $("atlas-fallback");
  fallback.hidden = false;
  $$("#atlas-toolbar button").forEach((btn) => { btn.disabled = true; });
  $("atlas-loader").classList.add("hidden");
  $("atlas-tooltip").hidden = true;
  $("atlas-hint").textContent = "Static fallback · select nodes below";
  renderAtlasFallback(graph, note);
}

async function initAtlas(stats, overviewSeq) {
  state.atlasSeq = (state.atlasSeq || 0) + 1;
  const seq = state.atlasSeq;
  let jobs = [];
  let sampleNote = "";
  try {
    const [first, second] = await Promise.all([
      api("/v1/jobs?limit=50&offset=0&sort=newest"),
      api("/v1/jobs?limit=50&offset=50&sort=newest"),
    ]);
    jobs = [...(first.data || []), ...(second.data || [])].slice(0, 100);
  } catch (err) {
    sampleNote = "Sampled job pages were unavailable; showing index totals and skill counts only.";
  }
  if (seq !== state.atlasSeq || overviewSeq !== state.overviewReq) return;

  if (state.atlas) {
    try { state.atlas.dispose(); } catch (err) { /* ignore */ }
    state.atlas = null;
  }
  const oldCanvas = $("atlas-canvas");
  if (oldCanvas) {
    const freshCanvas = document.createElement("canvas");
    freshCanvas.id = "atlas-canvas";
    freshCanvas.setAttribute("aria-hidden", "true");
    oldCanvas.replaceWith(freshCanvas);
  }
  state.atlasFallback = false;
  state.atlasPaused = false;
  $("atlas-tooltip").hidden = true;
  $("atlas-canvas").hidden = false;
  $("atlas-fallback").hidden = true;
  $("atlas-fallback").innerHTML = "";
  $("atlas-toolbar").removeAttribute("hidden");
  $$("#atlas-toolbar button").forEach((btn) => { btn.disabled = false; });
  $("atlas-loader").classList.remove("hidden");
  $("atlas-loader-text").textContent = "Plotting market graph…";

  const graph = buildAtlasGraph(stats, jobs);
  graph.sampleNote = sampleNote;
  state.atlasGraph = graph;
  renderAtlasMeta(graph);
  $("atlas-selection").innerHTML = '<span class="muted">Preparing the interactive map…</span>';

  const reduced = typeof window.matchMedia === "function" && window.matchMedia("(prefers-reduced-motion: reduce)").matches;
  state.atlasPaused = reduced;
  updateAtlasPauseButton();

  try {
    const mod = await import(new URL("./assets/market-scene.mjs", document.baseURI).href);
    if (seq !== state.atlasSeq) return;
    const scene = mod.createMarketScene({
      container: $("atlas-stage"),
      canvas: $("atlas-canvas"),
      graph,
      reducedMotion: reduced,
      onReady: () => {
        if (seq !== state.atlasSeq) return;
        $("atlas-loader").classList.add("hidden");
        $("atlas-hint").textContent = reduced ? "Reduced motion · orbit paused" : "Drag to orbit · Click a node";
      },
      onSelect: (nodeId) => {
        if (seq === state.atlasSeq) selectAtlasNode(nodeId, { fromScene: true });
      },
      onHover: (node, x, y) => {
        if (seq === state.atlasSeq) showAtlasTooltip(node, x, y);
      },
      onError: () => {
        if (seq === state.atlasSeq) useAtlasFallback(graph, "WebGL unavailable — showing an accessible static map");
      },
    });
    if (seq !== state.atlasSeq) {
      try { scene.dispose(); } catch (err) { /* ignore */ }
      return;
    }
    state.atlas = scene;
    if (reduced) {
      scene.setPaused(true);
      updateAtlasPauseButton();
    }
    selectAtlasNode(graph.selectedId || graph.center.id, { fromScene: true });
  } catch (err) {
    console.warn("Market Atlas module unavailable:", err);
    if (seq === state.atlasSeq) useAtlasFallback(graph, "Interactive view unavailable — showing an accessible static map");
  }
}

function handleAtlasToolbar(id) {
  if (state.atlasFallback) return;
  if (id === "atlas-pause") {
    state.atlasPaused = !state.atlasPaused;
    if (state.atlas) state.atlas.setPaused(state.atlasPaused);
    updateAtlasPauseButton();
    if (!state.atlasPaused) $("atlas-hint").textContent = "Drag to orbit · Click a node";
    return;
  }
  if (!state.atlas) return;
  if (id === "atlas-reset") {
    state.atlas.reset();
    selectAtlasNode(state.atlasGraph.center.id);
  } else if (id === "atlas-zoom-in") {
    state.atlas.zoom(0.86);
  } else if (id === "atlas-zoom-out") {
    state.atlas.zoom(1.16);
  }
}

function handleAtlasAction(event) {
  const btn = event.target.closest("[data-atlas-action]");
  if (!btn) return;
  const action = btn.dataset.atlasAction;
  const value = btn.dataset.value;
  if (action === "jobs") {
    switchTab("search");
  } else if (action === "market") {
    applyJobQuickFilter({ country: value });
  } else if (action === "skill") {
    applyJobQuickFilter({ skill: value });
  } else if (action === "company") {
    switchTab("companies");
    showCompany(value);
  } else if (action === "job") {
    openJob(Number(value));
  }
}

/* Jobs */
function jobCard(job) {
  const id = job.job_id != null ? job.job_id : job.id;
  const chips = [];
  if (job.seniority) chips.push('<span class="pill gray">' + esc(humanize(job.seniority)) + "</span>");
  if (job.employment_type) chips.push('<span class="pill gray">' + esc(humanize(job.employment_type)) + "</span>");
  if (job.workplace_type) chips.push('<span class="pill gray">' + esc(humanize(job.workplace_type)) + "</span>");
  const sal = salaryShort(job);
  if (sal) chips.push('<span class="pill good">' + esc(sal) + "</span>");
  if (job.easy_apply) chips.push('<span class="pill sky">Easy apply</span>');
  if (job.applicant_count != null) {
    chips.push('<span class="pill gray">' + esc(fmtInt(job.applicant_count) + (job.applicant_count_capped ? "+" : "") + " applicants") + "</span>");
  }
  if (job.repost_of) chips.push('<span class="pill warn">Repost</span>');
  if (job.closed_at) chips.push('<span class="pill bad">Closed</span>');
  const selected = Number(state.selectedJobId) === Number(id) ? " selected" : "";
  const posted = shortDate(job.posted_at || job.first_seen_at);
  const score = job.quality_score != null && Number.isFinite(Number(job.quality_score))
    ? '<span class="score" title="Completeness/quality score">q ' + Number(job.quality_score).toFixed(2) + "</span>" : "";
  return '<article class="job-card' + selected + '" role="button" tabindex="0" data-job-id="' + esc(id) + '" aria-label="Inspect ' +
    esc((job.title || "untitled role") + " at " + (job.company_name || "unknown company")) + '">' +
    '<div class="job-card-head"><div><h3>' + esc(job.title || "(untitled role)") + "</h3>" +
    '<p class="job-card-sub"><span>' + esc(job.company_name || "Unknown company") + '</span><span class="sep">·</span><span>' +
    esc(job.location || job.city || "Location not set") + "</span></p></div>" +
    '<div class="job-card-side"><span>' + esc(posted || "Recently") + "</span>" + score + "</div></div>" +
    '<div class="chips">' + chips.join("") + "</div></article>";
}

function currentFilterState() {
  return {
    q: $("f-q").value.trim(),
    company: $("f-company").value.trim(),
    country: $("f-country").value,
    seniority: $("f-seniority").value,
    employment: $("f-employment").value,
    workplace: $("f-workplace").value,
    posted: $("f-posted").value,
    skills: $("f-skills").value.trim(),
    sort: $("f-sort").value,
    salary: $("f-salary").checked,
    closed: $("f-closed").checked,
  };
}

function renderActiveFilters() {
  const f = currentFilterState();
  const items = [];
  if (f.q) items.push(["f-q", "Keywords: " + f.q]);
  if (f.company) items.push(["f-company", "Company: " + f.company]);
  if (f.country) items.push(["f-country", "Country: " + countryName(f.country)]);
  if (f.workplace) items.push(["f-workplace", "Workplace: " + humanize(f.workplace)]);
  if (f.seniority) items.push(["f-seniority", "Seniority: " + humanize(f.seniority)]);
  if (f.employment) items.push(["f-employment", "Employment: " + humanize(f.employment)]);
  if (f.posted) items.push(["f-posted", "Posted: " + (f.posted === "24h" ? "24 hours" : f.posted.replace("d", " days"))]);
  if (f.skills) items.push(["f-skills", "Skills: " + f.skills]);
  if (f.salary) items.push(["f-salary", "Salary disclosed"]);
  if (f.closed) items.push(["f-closed", "Include closed"]);
  $("active-filters").innerHTML = items.length
    ? items.map(([id, label]) =>
      '<button type="button" class="chip-btn active" data-clear-filter="' + id + '" aria-label="Remove filter: ' + esc(label) + '">' +
      esc(label) + '<svg class="icon" aria-hidden="true"><use href="#i-close"></use></svg></button>'
    ).join("") +
      (items.length > 1 ? '<button type="button" class="link-btn" data-clear-filter="all">Clear all</button>' : "")
    : '<span class="muted" style="font-size:11.5px">No filters applied — showing all active roles.</span>';
}

function clearFilter(id) {
  if (id === "all") { resetJobFilters(); }
  else {
    const el = $(id);
    if (!el) return;
    if (el.type === "checkbox") el.checked = false;
    else if (el.tagName === "SELECT") el.value = id === "f-sort" ? "relevance" : "";
    else el.value = "";
  }
  runSearch(1);
}

async function runSearch(page = 1) {
  state.page = Math.max(1, Math.floor(page) || 1);
  const f = currentFilterState();
  renderActiveFilters();
  const params = new URLSearchParams();
  ["q", "company", "country", "seniority", "employment", "workplace", "posted", "skills"].forEach((key) => {
    if (f[key]) params.set(key, f[key]);
  });
  if (f.sort) params.set("sort", f.sort);
  if (f.salary) params.set("salary", "1");
  if (f.closed) params.set("include_closed", "1");
  params.set("limit", String(state.limit));
  params.set("offset", String((state.page - 1) * state.limit));

  const results = $("results");
  results.setAttribute("aria-busy", "true");
  if (!state.jobsLoaded) {
    results.innerHTML = '<div class="job-skeleton card" aria-hidden="true"><span class="skeleton sk-label"></span><span class="skeleton sk-title"></span><span class="skeleton sk-line"></span></div><div class="job-skeleton card" aria-hidden="true"><span class="skeleton sk-label"></span><span class="skeleton sk-title"></span><span class="skeleton sk-line"></span></div>';
  }
  $("results-meta").textContent = "Searching roles…";
  $("pager").innerHTML = "";
  try {
    const res = await api("/v1/jobs?" + params.toString());
    state.jobsLoaded = true;
    state.total = Number(res.total) || 0;
    const data = res.data || [];
    const pages = Math.max(1, Math.ceil(state.total / state.limit));
    $("results-meta").textContent = fmtInt(state.total) + (res.total_capped ? "+" : "") + " roles · page " + state.page + " of " + pages;
    $("jobs-view-meta").textContent = fmtInt(state.total) + " matching roles in the local index";
    results.innerHTML = data.length
      ? data.map(jobCard).join("")
      : '<div class="empty-box"><strong>No roles matched these filters.</strong> Try broadening one filter or reset to see every active role. <button type="button" class="link-btn" data-clear-filter="all">Reset filters</button></div>';
    $("pager").innerHTML = pages > 1
      ? '<button type="button" id="prev-page"' + (state.page <= 1 ? " disabled" : "") + '>Prev</button>' +
        '<span class="muted">Page ' + state.page + " of " + pages + "</span>" +
        '<button type="button" id="next-page"' + (state.page >= pages ? " disabled" : "") + ">Next</button>"
      : "";
    $("results").setAttribute("aria-busy", "false");
  } catch (err) {
    state.jobsLoaded = false;
    $("results-meta").textContent = "Search unavailable";
    $("jobs-view-meta").textContent = "";
    results.innerHTML = errorHtml(err);
    $("results").setAttribute("aria-busy", "false");
  }
}

function factHtml(label, value) {
  if (value == null || value === "" || value === false) return "";
  return '<div class="fact"><span>' + esc(label) + "</span><strong>" + esc(value) + "</strong></div>";
}

function provenanceHtml(prov) {
  if (!prov) return '<div class="provenance-box"><p>No provenance record was returned for this role.</p></div>';
  const label = prov.confidence_label || "unknown";
  const pillClass = label === "high" ? "good" : label === "medium" ? "warn" : label === "low" ? "bad" : "gray";
  const confidence = prov.confidence != null ? Math.round(Number(prov.confidence) * 100) + "%" : "—";
  const detailConf = prov.detail_confidence != null ? Math.round(Number(prov.detail_confidence) * 100) + "%" : "—";
  const cells = [
    ["Source kind", prov.source_kind],
    ["Extraction", prov.extraction_method],
    ["Detail source", prov.detail_source],
    ["Detail extraction", prov.detail_extraction_method],
    ["First observed", shortDate(prov.first_observed_at)],
    ["Last observed", shortDate(prov.last_observed_at)],
    ["Detail observed", shortDate(prov.detail_observed_at)],
    ["Detail confidence", detailConf],
  ].filter(([, v]) => v && v !== "—");
  return '<div class="provenance-box"><div class="provenance-top"><strong>' + esc(humanize(label)) + ' confidence</strong>' +
    '<span class="pill ' + pillClass + '">' + esc(confidence) + " confidence</span></div>" +
    '<div class="provenance-grid">' + cells.map(([k, v]) => "<div><span>" + esc(k) + "</span><b>" + esc(v) + "</b></div>").join("") + "</div>" +
    (prov.source_endpoint || prov.detail_endpoint
      ? '<p><b>Source endpoint:</b> ' + esc(prov.source_endpoint || "—") + "<br><b>Detail endpoint:</b> " + esc(prov.detail_endpoint || "—") + "</p>"
      : "") +
    '<p>' + (prov.derived ? "Derived/normalized fields may be inferred from listing text and should be checked against the source." : "Observed directly from the listing record.") + "</p></div>";
}

function renderDetail(job) {
  const id = job.job_id != null ? job.job_id : job.id;
  const sal = salaryText(job);
  const companyName = job.company_name || (job.company && job.company.name) || "Unknown company";
  const location = job.location || [job.city, job.region, countryName(job.country_code)].filter(Boolean).join(", ") || "Location not set";
  const link = safeUrl(job.url) || ("https://www.linkedin.com/jobs/view/" + encodeURIComponent(id));
  const logoCompany = { company_name: companyName, company_logo_url: job.company_logo_url || (job.company && job.company.logo_url) };
  const applicants = job.applicant_count != null ? fmtInt(job.applicant_count) + (job.applicant_count_capped ? "+" : "") : "";
  const facts = [
    factHtml("Location", location),
    factHtml("Workplace", humanize(job.workplace_type)),
    factHtml("Seniority", humanize(job.seniority)),
    factHtml("Employment", humanize(job.employment_type)),
    factHtml("Posted", shortDate(job.posted_at_exact || job.posted_at)),
    factHtml("Applicants", applicants),
    factHtml("Salary", sal),
    factHtml("Detail status", humanize(job.detail_status)),
    factHtml("First seen", shortDate(job.first_seen_at)),
    factHtml("Last seen", shortDate(job.last_seen_at)),
    factHtml("Repost of", job.repost_of),
    factHtml("Closed", shortDate(job.closed_at)),
  ].filter(Boolean).join("");
  const skills = Array.isArray(job.skills) ? job.skills : [];
  const skillChips = skills.map((s) => '<button type="button" class="chip-btn" data-skill-chip="' + esc(s) + '">' + esc(s) + "</button>").join("");
  const score = Number(job.quality_score);
  const quality = job.quality_score != null && Number.isFinite(score)
    ? '<div class="quality-meter"><span>Quality</span><strong>' + score.toFixed(2) + '</strong><div class="bar-track"><div class="bar-fill" style="width:' +
      Math.max(0, Math.min(100, score * 100)).toFixed(0) + '%"></div></div><span title="Completeness/quality score for this listing">field fill &amp; evidence</span></div>'
    : "";
  const savedList = (() => { try { return localStorage.getItem("roledex_lead_list") || "default"; } catch (err) { return "default"; } })();
  $("detail").innerHTML =
    '<div class="company-header">' + companyLogoHtml(logoCompany) +
    "<div><h2>" + esc(job.title || "(untitled role)") + "</h2>" +
    "<p>" + esc(companyName) + " · " + esc(location) + " · job " + esc(id) + "</p></div></div>" +
    '<div class="chips">' +
      (job.easy_apply ? '<span class="pill sky">Easy apply</span>' : "") +
      (job.closed_at ? '<span class="pill bad">Closed</span>' : '<span class="pill good">Active</span>') +
      (sal ? '<span class="pill good">' + esc(sal) + "</span>" : '<span class="pill gray">Salary not disclosed</span>') +
    "</div>" +
    '<div class="detail-actions"><a class="btn btn-primary" href="' + esc(link) + '" target="_blank" rel="noopener noreferrer">Open on LinkedIn' +
      '<svg class="icon" aria-hidden="true"><use href="#i-arrow-up-right"></use></svg></a>' +
      '<button type="button" class="btn btn-secondary" id="copy-job-link" data-copy-url="' + esc(link) + '"><svg class="icon" aria-hidden="true"><use href="#i-copy"></use></svg>Copy link</button>' +
      (job.company_slug ? '<button type="button" class="btn btn-secondary" data-open-company="' + esc(job.company_slug) + '"><svg class="icon" aria-hidden="true"><use href="#i-building"></use></svg>Company profile</button>' : "") +
    "</div>" + quality +
    '<div class="facts-grid">' + facts + "</div>" +
    (skills.length ? '<div class="section-label">Skills · select one to filter jobs</div><div class="chips">' + skillChips + "</div>" : "") +
    '<div class="section-label">Description</div>' +
    '<details class="desc-box" open><summary>Read job description</summary><pre class="desc-text">' +
      esc(job.description || "(no description collected yet)") + "</pre></details>" +
    '<div class="section-label">Provenance &amp; confidence</div>' + provenanceHtml(job.provenance) +
    '<div class="section-label">Save to pipeline</div>' +
    '<div class="lead-box"><label class="sr-only" for="lead-list-name">Lead list name</label>' +
    '<input id="lead-list-name" type="text" placeholder="Lead list" value="' + esc(savedList) + '" autocomplete="off">' +
    '<label class="sr-only" for="lead-note">Lead note</label>' +
    '<input id="lead-note" type="text" placeholder="Note (optional)" autocomplete="off">' +
    '<button type="button" class="btn btn-primary" id="save-lead"><svg class="icon" aria-hidden="true"><use href="#i-bookmark"></use></svg>Save lead</button></div>';
}

async function showJob(jobId) {
  const id = Number(jobId);
  if (!Number.isFinite(id)) return;
  state.selectedJobId = id;
  $$(".job-card").forEach((card) => card.classList.toggle("selected", Number(card.dataset.jobId) === id));
  const layout = document.querySelector(".jobs-layout");
  if (layout) layout.classList.add("detail-open");
  const panel = $("detail-panel");
  if (panel) panel.scrollTop = 0;
  const req = (state.detailReq = (state.detailReq || 0) + 1);
  $("detail").innerHTML = '<div class="job-skeleton card" aria-hidden="true" style="border:0;background:transparent;padding:4px 0"><span class="skeleton sk-label"></span><span class="skeleton sk-title"></span><span class="skeleton sk-line"></span><span class="skeleton sk-line" style="margin-top:8px;width:76%"></span></div>';
  try {
    const job = await api("/v1/jobs/" + id + "?include_provenance=true");
    if (req !== state.detailReq) return;
    state.currentJob = job;
    renderDetail(job);
  } catch (err) {
    if (req !== state.detailReq) return;
    $("detail").innerHTML = errorHtml(err, ' <button type="button" class="link-btn" data-retry-job="' + esc(id) + '">Try again</button>');
  }
}

async function openJob(jobId) {
  switchTab("search", { load: false });
  if (!state.jobsLoaded) await runSearch(1);
  showJob(jobId);
}

async function copyText(text, okMessage) {
  try {
    if (navigator.clipboard && window.isSecureContext) await navigator.clipboard.writeText(text);
    else {
      const area = document.createElement("textarea");
      area.value = text; area.style.position = "fixed"; area.style.opacity = "0";
      document.body.appendChild(area); area.select(); document.execCommand("copy"); area.remove();
    }
    toast(okMessage || "Copied to clipboard");
  } catch (err) {
    toast("Couldn’t copy automatically — select the text manually.", true);
  }
}

async function refreshLeadCount() {
  try {
    const res = await api("/v1/leads?limit=1");
    if (res && res.total != null) setLeadBadge(res.total);
  } catch (err) { /* optional indicator */ }
}

async function saveLead(jobId) {
  const listName = ($("lead-list-name").value || "").trim() || "default";
  const note = ($("lead-note").value || "").trim();
  const btn = $("save-lead");
  if (btn) { btn.disabled = true; btn.textContent = "Saving…"; }
  try {
    await api("/v1/leads", { method: "POST", body: JSON.stringify({ job_id: Number(jobId), list_name: listName, note: note || null }) });
    try { localStorage.setItem("roledex_lead_list", listName); } catch (err) { /* ignore */ }
    toast('Saved to "' + listName + '"');
    if ($("lead-note")) $("lead-note").value = "";
    refreshLeadCount();
    if (btn) { btn.disabled = false; btn.innerHTML = '<svg class="icon" aria-hidden="true"><use href="#i-check"></use></svg>Saved'; }
  } catch (err) {
    toast(err.message, true);
    if (btn) { btn.disabled = false; btn.innerHTML = '<svg class="icon" aria-hidden="true"><use href="#i-bookmark"></use></svg>Save lead'; }
  }
}

/* Companies */
function companyHq(c) {
  const hq = c.headquarters || {};
  if (typeof c.hq === "string" && c.hq) return c.hq;
  const obj = c.hq && typeof c.hq === "object" ? c.hq : hq;
  return [obj.city, obj.region, obj.country_code || obj.country].filter(Boolean).join(", ");
}

function companySize(c) {
  if (c.size_min != null || c.size_max != null) return (c.size_min != null ? fmtInt(c.size_min) : "?") + "–" + (c.size_max != null ? fmtInt(c.size_max) : "?");
  const size = c.size && typeof c.size === "object" ? c.size : null;
  if (size && (size.min != null || size.max != null)) return (size.min != null ? fmtInt(size.min) : "?") + "–" + (size.max != null ? fmtInt(size.max) : "?");
  if (typeof c.size === "string" && c.size) return c.size;
  return "";
}

function companyCard(c) {
  const id = c.slug || c.id || c.company_id || c.name;
  const chips = [];
  if (c.industry) chips.push('<span class="pill gray">' + esc(c.industry) + "</span>");
  if (c.open_jobs) chips.push('<span class="pill good">' + esc(fmtInt(c.open_jobs)) + " open roles</span>");
  const size = companySize(c);
  if (size) chips.push('<span class="pill gray">' + esc(size) + "</span>");
  const selected = String(state.selectedCompany || "") === String(id) ? " selected" : "";
  return '<button type="button" class="company-card' + selected + '" data-identifier="' + esc(id) + '">' +
    '<div class="company-top">' + companyLogoHtml(c) + "<h3>" + esc(c.name || "(unnamed company)") + "</h3></div>" +
    '<div class="company-meta">' + esc(companyHq(c) || "Location not collected") + "</div>" +
    (chips.length ? '<div class="chips">' + chips.join("") + "</div>" : "") + "</button>";
}

async function loadCompanies() {
  state.companiesLoaded = true;
  const req = (state.companiesReq = (state.companiesReq || 0) + 1);
  const params = new URLSearchParams({ limit: "50" });
  const q = $("co-q").value.trim();
  if (q) params.set("q", q);
  if ($("co-industry").value.trim()) params.set("industry", $("co-industry").value.trim());
  if ($("co-country").value.trim()) params.set("country", $("co-country").value.trim().toUpperCase());
  if ($("co-size").value) params.set("size", $("co-size").value);
  if ($("co-hiring").checked) params.set("hiring", "1");
  if ($("co-profiled").checked) params.set("profiled", "1");
  $("company-cards").innerHTML = '<div class="empty-state compact"><span class="spinner" aria-hidden="true"></span><p>Loading companies…</p></div>';
  $("company-meta").textContent = "Loading companies…";
  try {
    const res = await api("/v1/companies?" + params.toString());
    if (req !== state.companiesReq) return;
    const total = Number(res.total) || 0;
    $("company-meta").textContent = fmtInt(total) + (total === 1 ? " company" : " companies") + ((res.data || []).length < total ? " · showing " + (res.data || []).length : "");
    $("companies-view-meta").textContent = fmtInt(total) + (total === 1 ? " employer" : " employers") + " in the local index";
    $("company-cards").innerHTML = (res.data || []).length
      ? res.data.map(companyCard).join("")
      : '<div class="empty-box">No companies matched. Try a broader search.</div>';
  } catch (err) {
    if (req !== state.companiesReq) return;
    $("company-meta").textContent = "Companies unavailable";
    $("company-cards").innerHTML = errorHtml(err);
  }
}

async function showCompany(identifier) {
  if (!identifier) return;
  state.selectedCompany = identifier;
  $$(".company-card").forEach((card) => card.classList.toggle("selected", card.dataset.identifier === String(identifier)));
  const layout = $("company-detail").closest(".split-layout");
  if (layout && window.innerWidth <= 1180) layout.classList.add("company-detail-open");
  $("company-detail").scrollTop = 0;
  $("company-detail-body").innerHTML = '<div class="empty-state compact"><span class="spinner" aria-hidden="true"></span><p>Loading company profile…</p></div>';
  try {
    const res = await api("/v1/companies/" + encodeURIComponent(identifier));
    const c = res.company || {};
    const id = c.slug || c.id || c.company_id || identifier;
    const hq = companyHq(c);
    const size = companySize(c);
    const website = safeUrl(c.website);
    const rows = [
      factHtml("HQ", hq),
      factHtml("Industry", c.industry),
      factHtml("Company size", size),
      factHtml("Followers", c.followers != null ? fmtInt(c.followers) : ""),
      factHtml("Open roles", c.open_jobs != null ? fmtInt(c.open_jobs) : ""),
    ].filter(Boolean).join("");
    const jobs = res.jobs || [];
    const jobList = jobs.length
      ? jobs.map((job) => '<button type="button" class="mini-job" data-job-id="' + esc(job.job_id != null ? job.job_id : job.id) + '"><strong>' +
          esc(job.title || "(untitled role)") + "</strong><span>" + esc([job.location || job.city, salaryShort(job)].filter(Boolean).join(" · ") || "View role") + "</span></button>").join("")
      : '<p class="muted">No open roles linked to this employer in the current index.</p>';
    $("company-detail-body").innerHTML =
      '<div class="company-header">' + companyLogoHtml(c) + "<div><h2>" + esc(c.name || "(unnamed company)") + "</h2><p>" +
        esc([hq, c.industry].filter(Boolean).join(" · ") || "Company profile") + "</p></div></div>" +
      '<div class="company-detail-actions">' +
        '<button type="button" class="btn btn-primary btn-sm" id="co-follow"><svg class="icon" aria-hidden="true"><use href="#i-plus"></use></svg>Follow</button>' +
        '<button type="button" class="btn btn-secondary btn-sm" id="co-employees"><svg class="icon" aria-hidden="true"><use href="#i-users"></use></svg>People</button>' +
        '<button type="button" class="btn btn-secondary btn-sm" id="co-posts"><svg class="icon" aria-hidden="true"><use href="#i-message"></use></svg>Posts</button>' +
        (website ? '<a class="btn btn-ghost btn-sm" href="' + esc(website) + '" target="_blank" rel="noopener noreferrer">Website<svg class="icon" aria-hidden="true"><use href="#i-arrow-up-right"></use></svg></a>' : "") +
      "</div>" +
      (rows ? '<div class="facts-grid">' + rows + "</div>" : "") +
      (c.description ? '<p class="company-description">' + esc(c.description) + "</p>" : "") +
      '<div id="co-account"></div>' +
      '<div class="company-subsection"><div class="sub-heading"><h4>Open roles</h4><span class="pill gray">' + esc(jobs.length) + "</span></div>" +
      '<div class="company-detail-jobs">' + jobList + "</div></div>";
    $("co-follow").addEventListener("click", async () => {
      const btn = $("co-follow");
      if (btn) btn.disabled = true;
      try {
        const r = await api("/v1/companies/" + encodeURIComponent(id) + "/follow", { method: "POST" });
        toast("Following " + (r.company || c.name || "company"));
        if (btn) { btn.innerHTML = '<svg class="icon" aria-hidden="true"><use href="#i-check"></use></svg>Following'; }
      } catch (err) {
        toast(err.message, true);
        if (btn) btn.disabled = false;
      }
    });
    $("co-employees").addEventListener("click", async () => {
      const wrap = $("co-account");
      wrap.innerHTML = '<div class="company-subsection"><div class="sub-heading"><h4>People</h4><span class="spinner" aria-hidden="true"></span></div></div>';
      try {
        const r = await api("/v1/companies/" + encodeURIComponent(id) + "/employees?limit=25");
        const rowsHtml = (r.data || []).map((p) => personRow(p)).join("");
        wrap.innerHTML = '<div class="company-subsection"><div class="sub-heading"><h4>People</h4><span class="pill gray">' + fmtInt(r.total != null ? r.total : (r.data || []).length) + '</span></div><div class="people-list">' + (rowsHtml || '<p class="muted">No people found for this company.</p>') + "</div></div>";
      } catch (err) {
        wrap.innerHTML = '<div class="company-subsection">' + errorHtml(err) + "</div>";
      }
    });
    $("co-posts").addEventListener("click", async () => {
      const wrap = $("co-account");
      wrap.innerHTML = '<div class="company-subsection"><div class="sub-heading"><h4>Posts</h4><span class="spinner" aria-hidden="true"></span></div></div>';
      try {
        const r = await api("/v1/companies/" + encodeURIComponent(id) + "/posts?limit=10");
        const posts = (r.data || []).map(postItem).join("");
        wrap.innerHTML = '<div class="company-subsection"><div class="sub-heading"><h4>Posts</h4><span class="pill gray">' + fmtInt((r.data || []).length) + '</span></div>' + (posts || '<p class="muted">No posts collected.</p>') + "</div>";
      } catch (err) {
        wrap.innerHTML = '<div class="company-subsection">' + errorHtml(err) + "</div>";
      }
    });
  } catch (err) {
    $("company-detail-body").innerHTML = errorHtml(err);
  }
}

function postItem(p) {
  const author = p.author_name || p.author || (p.person && p.person.name) || "Post";
  const text = p.text || p.content || p.body || "";
  return '<article class="post-item"><div class="post-meta"><strong>' + esc(author) + "</strong><time>" +
    esc(shortDate(p.posted_at || p.created_at)) + "</time></div>" + (text ? "<p>" + esc(text) + "</p>" : "") + "</article>";
}

function personRow(p, subOverride) {
  const id = p.public_id || p.person_id || p.id || "";
  const name = p.name || id || "Unnamed person";
  const sub = subOverride || [p.headline, p.company_name || p.company, p.location].filter(Boolean).join(" · ");
  return '<div class="person-row"><div class="person-row-main"><span class="person-avatar" aria-hidden="true">' + esc(initials(name)) +
    "</span><div><strong>" + esc(name) + '</strong><span class="sub">' + esc(sub || "Profile captured") + "</span></div></div>" +
    '<button type="button" class="table-action link-person" data-public-id="' + esc(id) + '">View</button></div>';
}

/* Account & people */
function loadAccount() {
  state.accountLoaded = true;
  loadPeople();
  $("account-summary").innerHTML = '<div class="empty-state compact"><span class="spinner" aria-hidden="true"></span><p>Loading account…</p></div>';
  $("account-connections").innerHTML = '<p class="muted">Loading connections…</p>';
  $("account-invitations").innerHTML = '<p class="muted">Loading invitations…</p>';
  $("account-conversations").innerHTML = '<p class="muted">Loading conversations…</p>';
  Promise.allSettled([
    api("/v1/accounts"),
    api("/v1/connections?limit=50"),
    api("/v1/invitations?limit=50"),
    api("/v1/conversations?limit=25"),
  ]).then(([accountsRes, connectionsRes, invitationsRes, conversationsRes]) => {
    if (accountsRes.status === "rejected") {
      const err = accountsRes.reason;
      $("account-summary").innerHTML = errorHtml(err);
      $("account-connections").innerHTML = '<p class="muted">Account access required.</p>';
      $("account-invitations").innerHTML = '<p class="muted">Account access required.</p>';
      $("account-conversations").innerHTML = '<p class="muted">Account access required.</p>';
      return;
    }
    const accounts = Array.isArray(accountsRes.value) ? accountsRes.value : (accountsRes.value && accountsRes.value.data) || [];
    renderAccountSummary(accounts[0]);
    if (connectionsRes.status === "fulfilled") renderConnections(connectionsRes.value);
    else $("account-connections").innerHTML = errorHtml(connectionsRes.reason);
    if (invitationsRes.status === "fulfilled") renderInvitations(invitationsRes.value);
    else $("account-invitations").innerHTML = errorHtml(invitationsRes.reason);
    if (conversationsRes.status === "fulfilled") renderConversations(conversationsRes.value);
    else $("account-conversations").innerHTML = errorHtml(conversationsRes.reason);
  });
}

function renderAccountSummary(account) {
  if (!account) {
    $("account-summary").innerHTML = '<div class="empty-box">No simulated account is available for this API key.</div>';
    return;
  }
  const name = account.name || account.account_id || "Account";
  const limits = account.limits || {};
  const warmup = limits.warmup || {};
  const keys = Object.keys(limits).filter((k) => k !== "warmup" && limits[k] && typeof limits[k] === "object" && limits[k].daily_limit != null);
  const cards = keys.map((key) => {
    const value = limits[key];
    const used = Number(value.daily_used || 0), daily = Number(value.daily_limit || 0);
    const pct = daily > 0 ? Math.min(100, Math.round((used / daily) * 100)) : 0;
    const fillClass = pct >= 100 ? " full" : pct >= 80 ? " high" : "";
    return '<div class="limit-card"><div class="limit-card-top"><div>' + esc(humanize(key)) + "</div><span>" + used + " / " + daily + " today</span></div>" +
      '<div class="limit-track"><div class="limit-fill' + fillClass + '" style="width:' + pct + '%"></div></div>' +
      '<div class="limit-meta"><span>' + esc(value.daily_remaining != null ? value.daily_remaining + " left today" : "") + "</span><span>" +
      esc(value.weekly_remaining != null ? value.weekly_remaining + " left this week" : value.weekly_used != null ? value.weekly_used + " / " + value.weekly_limit + " this week" : "") + "</span></div></div>";
  }).join("");
  $("account-summary").innerHTML =
    '<div class="account-headline"><div class="person-avatar" style="width:44px;height:44px;font-size:14px" aria-hidden="true">' + esc(initials(name)) + "</div>" +
    "<div><h3>" + esc(name) + '</h3><p class="muted" style="margin-top:2px">' + esc(account.headline || "Simulated local account") + "</p></div>" +
    '<button type="button" class="btn btn-secondary btn-sm" id="account-refresh" style="margin-left:auto"><svg class="icon" aria-hidden="true"><use href="#i-refresh"></use></svg>Refresh</button>' +
    "</div>" +
    '<div class="chips"><span class="pill ' + (account.status === "ok" ? "good" : "bad") + '">' + esc(humanize(account.status || "unknown")) + "</span>" +
    (account.simulated ? '<span class="pill sky">Simulated locally</span>' : "") +
    '<span class="pill gray">' + esc(fmtInt(account.connections_count || 0)) + " connections</span>" +
    (account.unread_messages ? '<span class="pill warn">' + esc(fmtInt(account.unread_messages)) + " unread</span>" : "") + "</div>" +
    (Number(warmup.days_remaining) > 0
      ? '<p class="muted" style="font-size:11px;margin:10px 0">Warm-up: limits scaled ×' + esc(Number(warmup.scale || 1).toFixed(2)) + " · " + esc(warmup.days_remaining) + " day(s) remaining.</p>"
      : "") +
    (cards ? '<div class="limits-grid" style="margin-top:12px">' + cards + "</div>" : "");
  $("account-refresh").addEventListener("click", loadAccount);
}

function renderConnections(res) {
  const data = res.data || [];
  $("account-connections-count").textContent = fmtInt(res.total != null ? res.total : data.length);
  $("account-connections").innerHTML = data.length
    ? data.map((p) => personRow(p, [p.headline, p.company_name, p.connected_at ? "Connected " + shortDate(p.connected_at) : ""].filter(Boolean).join(" · "))).join("")
    : '<p class="muted" style="font-size:12px">No connections yet.</p>';
}

function renderInvitations(res) {
  const data = res.data || [];
  $("account-invitations").innerHTML = data.length
    ? data.map((inv) => {
      const p = inv.person || { name: inv.person_name || "Unknown person", public_id: inv.person_id, headline: inv.headline };
      const sub = [p.headline, inv.direction ? humanize(inv.direction) + " · " + humanize(inv.status || "pending") : humanize(inv.status || "pending"), shortDate(inv.created_at)].filter(Boolean).join(" · ");
      return personRow(p, sub);
    }).join("")
    : '<p class="muted" style="font-size:12px">No pending invitations.</p>';
}

function renderConversations(res) {
  const data = res.data || [];
  $("account-conversations").innerHTML = data.length
    ? data.map((c) => {
      const p = c.person || {};
      const name = p.name || "Conversation";
      const preview = [c.last_sender === "account" ? "You: " : "", c.last_message || "No messages yet"].join("");
      const unread = c.unread_count ? " · " + c.unread_count + " unread" : "";
      return '<div class="person-row"><div class="person-row-main"><span class="person-avatar" aria-hidden="true">' + esc(initials(name)) +
        "</span><div><strong>" + esc(name) + '</strong><span class="sub">' + esc((preview + unread + " · " + shortDate(c.last_message_at || c.created_at)).trim()) + "</span></div></div>" +
        '<button type="button" class="table-action open-convo" data-conversation-id="' + esc(c.id) + '">Open</button></div>';
    }).join("")
    : '<p class="muted" style="font-size:12px">No conversations yet. Open a connection to send a message.</p>';
}

async function openConversation(id, fallbackName) {
  const container = $("account-conversation");
  container.innerHTML = '<div class="empty-state compact"><span class="spinner" aria-hidden="true"></span><p>Loading conversation…</p></div>';
  try {
    const convo = await api("/v1/conversations/" + encodeURIComponent(id));
    state.currentConversation = convo;
    const person = convo.person || {};
    const name = person.name || fallbackName || "Conversation";
    const messages = convo.messages || [];
    const bubbles = messages.length
      ? messages.map((m) => {
        const mine = !!m.from_me || m.sender === "account";
        const text = m.body || m.text || "";
        return '<div class="msg"' + (mine ? ' style="align-self:flex-end;background:var(--brand-soft)"' : "") + "><strong>" + esc(mine ? "You" : name) +
          " <time>" + esc(shortDate(m.created_at)) + "</time></strong>" + esc(text) + "</div>";
      }).join("")
      : '<p class="muted" style="font-size:12px">No messages in this conversation yet.</p>';
    container.innerHTML = '<div class="sub-heading" style="margin-bottom:10px"><h4>' + esc(name) + '</h4><span class="pill gray">' + esc(messages.length) + " messages</span></div>" +
      '<div class="convo-messages">' + bubbles + "</div>" +
      '<div class="lead-box"><label class="sr-only" for="convo-message">Message</label>' +
      '<input id="convo-message" type="text" placeholder="Write a message…" autocomplete="off">' +
      '<button type="button" class="btn btn-primary" id="convo-send"><svg class="icon" aria-hidden="true"><use href="#i-send"></use></svg>Send</button></div>';
    $("convo-send").addEventListener("click", async () => {
      const input = $("convo-message");
      const body = (input.value || "").trim();
      if (!body) { input.focus(); return; }
      const btn = $("convo-send");
      btn.disabled = true;
      try {
        await api("/v1/messages", { method: "POST", body: JSON.stringify({ conversation_id: convo.id, message: body }) });
        toast("Message sent");
        await openConversation(id, name);
        if (state.accountLoaded) refreshAccountLists();
      } catch (err) {
        toast(err.message, true);
        if (btn) btn.disabled = false;
      }
    });
  } catch (err) {
    container.innerHTML = errorHtml(err);
  }
}

function refreshAccountLists() {
  Promise.allSettled([api("/v1/connections?limit=50"), api("/v1/invitations?limit=50"), api("/v1/conversations?limit=25")]).then(([c, i, v]) => {
    if (c.status === "fulfilled") renderConnections(c.value);
    if (i.status === "fulfilled") renderInvitations(i.value);
    if (v.status === "fulfilled") renderConversations(v.value);
  });
}

function personCard(p) {
  const id = p.public_id || p.person_id || p.id || "";
  const name = p.name || "Unnamed person";
  const selected = String(state.selectedPerson || "") === String(id) ? " selected" : "";
  return '<article class="person-card' + selected + '" role="button" tabindex="0" data-public-id="' + esc(id) + '" aria-label="View ' + esc(name) + '">' +
    '<div class="person-card-top"><span class="person-avatar" aria-hidden="true">' + esc(initials(name)) + "</span><h3>" + esc(name) + "</h3></div>" +
    "<p>" + esc([p.headline, p.location].filter(Boolean).join(" · ") || "Profile captured locally") + "</p>" +
    '<div class="chips">' +
      (p.company_name ? '<span class="pill gray">' + esc(p.company_name) + "</span>" : "") +
      (p.connection_degree != null ? '<span class="pill sky">' + esc(humanize(p.connection_degree)) + " degree</span>" : "") +
    "</div></article>";
}

async function loadPeople() {
  state.peopleLoaded = true;
  const q = $("p-q").value.trim();
  const params = new URLSearchParams({ limit: "30" });
  if (q) params.set("q", q);
  $("people-meta").textContent = "Searching people…";
  try {
    const res = await api("/v1/people?" + params.toString());
    $("people-meta").textContent = fmtInt(res.total || 0) + " people" + ((res.data || []).length < (res.total || 0) ? " · showing " + (res.data || []).length : "");
    $("people-cards").innerHTML = (res.data || []).length
      ? res.data.map(personCard).join("")
      : '<div class="empty-box">No people matched this search.</div>';
  } catch (err) {
    $("people-meta").textContent = "People unavailable";
    $("people-cards").innerHTML = errorHtml(err);
  }
}

async function showPerson(publicId) {
  if (!publicId) return;
  state.selectedPerson = publicId;
  $$(".person-card").forEach((card) => card.classList.toggle("selected", card.dataset.publicId === String(publicId)));
  $("person-detail").innerHTML = '<div class="empty-state compact"><span class="spinner" aria-hidden="true"></span><p>Loading profile…</p></div>';
  try {
    const [personRes, postsRes] = await Promise.allSettled([
      api("/v1/people/" + encodeURIComponent(publicId)),
      api("/v1/people/" + encodeURIComponent(publicId) + "/posts?limit=10"),
    ]);
    if (personRes.status === "rejected") throw personRes.reason;
    const p = personRes.value || {};
    const name = p.name || publicId;
    const profile = safeUrl(p.profile_url);
    const skills = Array.isArray(p.skills) ? p.skills : [];
    const experience = Array.isArray(p.experience) ? p.experience : [];
    const posts = postsRes.status === "fulfilled" ? (postsRes.value.data || []) : [];
    const expHtml = experience.map((e) => "<li><strong>" + esc(e.title || "Role") + "</strong> · " + esc(e.company || "—") +
      (e.start_year || e.end_year ? " (" + esc(e.start_year || "?") + "–" + esc(e.end_year || "present") + ")" : "") + "</li>").join("");
    $("person-detail").innerHTML =
      '<div class="person-row-main" style="align-items:flex-start;gap:12px"><span class="person-avatar" style="width:44px;height:44px;font-size:14px" aria-hidden="true">' + esc(initials(name)) + "</span>" +
      "<div><h2>" + esc(name) + '</h2><p class="company">' + esc([p.headline, p.location].filter(Boolean).join(" · ") || "Profile captured locally") + "</p></div></div>" +
      '<div class="chips" style="margin-top:10px">' +
        (p.company_name ? '<span class="pill gray">' + esc(p.company_name) + "</span>" : "") +
        (p.connection_degree != null ? '<span class="pill sky">' + esc(humanize(p.connection_degree)) + " degree</span>" : "") +
      "</div>" +
      '<div class="detail-actions" style="margin:12px 0">' +
        '<button type="button" class="btn btn-primary btn-sm" id="person-connect"><svg class="icon" aria-hidden="true"><use href="#i-plus"></use></svg>Connect</button>' +
        (profile ? '<a class="btn btn-secondary btn-sm" href="' + esc(profile) + '" target="_blank" rel="noopener noreferrer">Profile<svg class="icon" aria-hidden="true"><use href="#i-arrow-up-right"></use></svg></a>' : "") +
      "</div>" +
      (p.about ? '<p class="muted" style="font-size:12px;line-height:1.6;margin-bottom:10px">' + esc(p.about) + "</p>" : "") +
      (skills.length ? '<div class="chips" style="margin-bottom:12px">' + skills.map((s) => '<span class="pill gray">' + esc(s) + "</span>").join("") + "</div>" : "") +
      (expHtml ? '<div class="sub-heading"><h4>Experience</h4></div><ul style="margin-bottom:12px">' + expHtml + "</ul>" : "") +
      '<div class="sub-heading"><h4>Recent posts</h4><span class="pill gray">' + esc(posts.length) + "</span></div>" +
      (posts.length ? posts.map((post) => postItem(Object.assign({ author_name: name }, post))).join("") : '<p class="muted" style="font-size:12px">No posts collected for this person.</p>');
    $("person-connect").addEventListener("click", async () => {
      const btn = $("person-connect");
      btn.disabled = true;
      try {
        await api("/v1/invitations", { method: "POST", body: JSON.stringify({ person_id: publicId, public_id: publicId, message: "Hi " + name.split(" ")[0] + ", I’d like to connect." }) });
        toast("Connection request sent to " + name);
        btn.innerHTML = '<svg class="icon" aria-hidden="true"><use href="#i-check"></use></svg>Request sent';
        if (state.accountLoaded) refreshAccountLists();
      } catch (err) {
        toast(err.message, true);
        btn.disabled = false;
      }
    });
  } catch (err) {
    $("person-detail").innerHTML = errorHtml(err);
  }
}

/* Watchlists */
function watchlistFilters(w) {
  const f = w.filters || {};
  const pills = [];
  if (w.location) pills.push('<span class="pill gray">' + esc(w.location) + "</span>");
  if (f.posted) pills.push('<span class="pill gray">Posted ' + esc(f.posted) + "</span>");
  if (f.workplace) pills.push('<span class="pill gray">' + esc(humanize(f.workplace)) + "</span>");
  if (f.employment) pills.push('<span class="pill gray">' + esc(humanize(f.employment)) + "</span>");
  if (f.easy_apply) pills.push('<span class="pill sky">Easy apply</span>');
  return pills.join("");
}

async function loadWatchlists() {
  state.watchlistsLoaded = true;
  $("watchlists-count").textContent = "Loading watchlists…";
  try {
    const res = await api("/v1/watchlists");
    const list = res.data || [];
    const activeCount = list.filter((w) => w.active).length;
    $("watchlists-count").textContent = fmtInt(list.length) + " watchlist" + (list.length === 1 ? "" : "s") + " · " + activeCount + " active";
    $("watchlists-meta").textContent = activeCount ? activeCount + " running automatically" : "All watchlists paused";
    $("watchlists").innerHTML = list.length
      ? list.map((w) => {
        const lastRun = w.last_run_at ? "Last run " + timeAgo(w.last_run_at) : "Never run";
        return '<article class="watchlist-card"><div class="watchlist-head"><div><h3>' + esc(w.name) + '</h3><p class="sub">' + esc(w.keywords) + "</p></div>" +
          '<span class="pill ' + (w.active ? "good" : "gray") + '">' + (w.active ? "Active" : "Paused") + "</span></div>" +
          '<div class="chips">' + watchlistFilters(w) + '<span class="pill gray">' + esc(lastRun) + "</span></div>" +
          '<div class="wl-actions">' +
            '<button type="button" class="btn btn-primary btn-sm" data-wl-run="' + esc(w.id) + '"' + (w.active ? "" : " disabled") + '><svg class="icon" aria-hidden="true"><use href="#i-play"></use></svg>Run now</button>' +
            '<button type="button" class="btn btn-secondary btn-sm" data-wl-toggle="' + esc(w.id) + '" data-active="' + (w.active ? "1" : "0") + '">' + (w.active ? "Pause" : "Activate") + "</button>" +
            '<button type="button" class="btn btn-ghost btn-sm" data-wl-delete="' + esc(w.id) + '" data-name="' + esc(w.name) + '"><svg class="icon" aria-hidden="true"><use href="#i-trash"></use></svg>Delete</button>' +
          "</div></article>";
      }).join("")
      : '<div class="empty-box"><strong>No watchlists yet.</strong> Create one on the right to track a search continuously.</div>';
  } catch (err) {
    $("watchlists-count").textContent = "Watchlists unavailable";
    $("watchlists").innerHTML = errorHtml(err);
  }
}

async function handleWatchlistAction(event) {
  const runBtn = event.target.closest("[data-wl-run]");
  const toggleBtn = event.target.closest("[data-wl-toggle]");
  const delBtn = event.target.closest("[data-wl-delete]");
  if (runBtn) {
    const id = runBtn.dataset.wlRun;
    runBtn.disabled = true;
    runBtn.textContent = "Running…";
    try {
      const r = await api("/v1/watchlists/" + encodeURIComponent(id) + "/run?limit=10", { method: "POST" });
      const bits = [fmtInt(r.new_jobs || 0) + " new", fmtInt(r.updated_jobs || 0) + " updated"];
      if (r.errors && r.errors.length) bits.push(r.errors.join("; "));
      toast("Watchlist run complete: " + bits.join(" · "), Boolean(r.errors && r.errors.length));
      loadWatchlists();
    } catch (err) {
      toast(err.message, true);
      runBtn.disabled = false;
      runBtn.innerHTML = '<svg class="icon" aria-hidden="true"><use href="#i-play"></use></svg>Run now';
    }
  } else if (toggleBtn) {
    const id = toggleBtn.dataset.wlToggle;
    const next = toggleBtn.dataset.active !== "1";
    toggleBtn.disabled = true;
    try {
      await api("/v1/watchlists/" + encodeURIComponent(id), { method: "PATCH", body: JSON.stringify({ active: next }) });
      toast(next ? "Watchlist activated" : "Watchlist paused");
      loadWatchlists();
    } catch (err) {
      toast(err.message, true);
      toggleBtn.disabled = false;
    }
  } else if (delBtn) {
    const id = delBtn.dataset.wlDelete;
    if (!window.confirm('Delete watchlist "' + (delBtn.dataset.name || id) + '"? This cannot be undone.')) return;
    delBtn.disabled = true;
    try {
      await api("/v1/watchlists/" + encodeURIComponent(id), { method: "DELETE" });
      toast("Watchlist deleted");
      loadWatchlists();
    } catch (err) {
      toast(err.message, true);
      delBtn.disabled = false;
    }
  }
}

async function saveWatchlist(event) {
  event.preventDefault();
  const form = $("watchlist-form");
  const name = $("w-name").value.trim(), keywords = $("w-keywords").value.trim();
  if (!name || !keywords) return;
  const filters = {};
  const posted = $("w-posted").value, workplace = $("w-workplace").value, employment = $("w-employment").value;
  if (posted) filters.posted = posted;
  if (workplace) filters.workplace = workplace.replace(/_/g, "-");
  if (employment) filters.employment = employment.replace(/_/g, "-");
  if ($("w-easy").checked) filters.easy_apply = true;
  const btn = form.querySelector('button[type="submit"]');
  if (btn) btn.disabled = true;
  try {
    await api("/v1/watchlists", { method: "POST", body: JSON.stringify({
      name: name, keywords: keywords, location: $("w-location").value.trim() || "Worldwide", filters: filters, active: $("w-active").checked,
    }) });
    toast('Watchlist "' + name + '" created');
    form.reset();
    $("w-location").value = "Worldwide";
    $("w-active").checked = true;
    loadWatchlists();
  } catch (err) {
    toast(err.message, true);
  } finally {
    if (btn) btn.disabled = false;
  }
}

/* Leads */
function renderLeadLists(lists, activeName, totalLeads) {
  const allCount = lists.reduce((sum, l) => sum + Number(l.lead_count || 0), 0);
  $("lead-lists").innerHTML =
    '<button type="button" class="chip-btn' + (!activeName ? " active" : "") + '" data-lead-list="">All leads<span class="count">' + fmtInt(allCount) + "</span></button>" +
    lists.map((l) => '<button type="button" class="chip-btn' + (activeName === l.name ? " active" : "") + '" data-lead-list="' + esc(l.name) + '">' +
      esc(l.name) + '<span class="count">' + fmtInt(l.lead_count) + "</span></button>").join("");
  if (!activeName) setLeadBadge(totalLeads != null ? totalLeads : allCount);
}

async function loadLeads() {
  state.leadsLoaded = true;
  const listName = $("leads-list").value.trim();
  const params = new URLSearchParams({ limit: "100" });
  if (listName) params.set("list_name", listName);
  if (!state.leadsLoadedOnce) $("leads").innerHTML = '<div class="empty-state compact"><span class="spinner" aria-hidden="true"></span><p>Loading saved leads…</p></div>';
  const [listsRes, leadsRes] = await Promise.allSettled([api("/v1/lead-lists"), api("/v1/leads?" + params.toString())]);
  state.leadsLoadedOnce = true;
  if (listsRes.status === "fulfilled") renderLeadLists(listsRes.value.data || [], listName, null);
  if (leadsRes.status === "rejected") {
    $("leads").innerHTML = errorHtml(leadsRes.reason);
    return;
  }
  const res = leadsRes.value;
  const data = res.data || [];
  if (!listName) {
    state.leadCount = res.total || 0;
    setLeadBadge(state.leadCount);
    if (listsRes.status === "fulfilled") renderLeadLists(listsRes.value.data || [], "", state.leadCount);
  }
  if (!data.length) {
    $("leads").innerHTML = '<div class="empty-box">' + (listName ? 'No leads in the "' + esc(listName) + '" list.' : "No saved leads yet. Open any job and use Save lead to add it here.") + "</div>";
    return;
  }
  const rows = data.map((lead) => {
    const jobId = lead.job_id || (lead.lead_type === "job" || lead.type === "job" ? lead.target_id : null);
    const title = lead.title || "(untitled lead)";
    const subtitle = lead.subtitle || lead.company_name || "";
    const url = safeUrl(lead.url);
    return "<tr><td><strong>" + esc(title) + "</strong>" + (subtitle ? '<div class="muted" style="font-size:11px;margin-top:2px">' + esc(subtitle) + "</div>" : "") + "</td>" +
      '<td><span class="pill gray">' + esc(lead.list_name || "default") + "</span></td>" +
      '<td class="lead-note">' + esc(lead.note || "—") + "</td>" +
      '<td class="nowrap muted">' + esc(shortDate(lead.created_at)) + "</td>" +
      '<td class="nowrap"><div style="display:flex;gap:6px;justify-content:flex-end">' +
        (jobId ? '<button type="button" class="table-action" data-lead-job="' + esc(jobId) + '">View job</button>' : "") +
        (url ? '<a class="table-action" href="' + esc(url) + '" target="_blank" rel="noopener noreferrer" aria-label="Open source for ' + esc(title) + '">Source</a>' : "") +
      "</div></td></tr>";
  }).join("");
  $("leads").innerHTML = '<table class="data-table"><thead><tr><th>Role</th><th>List</th><th>Note</th><th>Saved</th><th></th></tr></thead><tbody>' + rows + "</tbody></table>";
}

/* Dataset */
function downloadCard(format, title, desc, day) {
  return '<button type="button" class="download-card" data-download-kind="' + (day ? "day" : "all") + '" data-download-format="' + format + '"' + (day ? ' data-download-day="' + esc(day) + '"' : "") + ">" +
    '<span class="download-icon"><svg class="icon" aria-hidden="true"><use href="#i-download"></use></svg></span>' +
    "<span><strong>" + esc(title) + "</strong><span>" + esc(desc) + "</span></span></button>";
}

function renderDatasetSummary(s) {
  const totalActive = Number(s.active_jobs) || 0;
  const withSalary = Number(s.jobs_with_parsed_salary) || 0;
  const salaryShare = totalActive ? ((withSalary / totalActive) * 100).toFixed(1) : "0.0";
  $("dataset-cards").innerHTML = [
    kpiCard({ label: "Active jobs", icon: "i-briefcase", value: fmtInt(s.active_jobs), accent: true, sub: esc(fmtInt(s.active_jobs) + " active of " + fmtInt(s.total_jobs) + " indexed") }),
    kpiCard({ label: "Employers", icon: "i-building", value: fmtInt(s.total_companies), sub: esc("Across the local index") }),
    kpiCard({ label: "Schema columns", icon: "i-database", value: fmtInt(s.column_count), sub: esc(s.schema || "canonical schema") }),
    kpiCard({ label: "Parsed salaries", icon: "i-money", value: fmtInt(s.jobs_with_parsed_salary), sub: '<span class="pill sky">' + esc(salaryShare) + "%</span> of active roles" }),
  ].join("");
  const coverage = s.coverage_start && s.coverage_end ? (s.coverage_start === s.coverage_end ? shortDate(s.coverage_start) : shortDate(s.coverage_start) + " – " + shortDate(s.coverage_end)) : "—";
  $("dataset-meta").textContent = (s.schema || "Dataset") + " · coverage " + coverage;
  $("dataset-links").innerHTML =
    downloadCard("parquet", "Parquet · full index", "Typed columnar download for analytics · current jobs") +
    downloadCard("csv", "CSV · full index", "Universal spreadsheet-friendly export · current jobs") +
    downloadCard("jsonl", "JSONL · full index", "One JSON object per line · current jobs") +
    (s.coverage_end ? downloadCard("csv", "Latest daily cohort", "Daily CSV for " + s.coverage_end + " · generated from the active index", s.coverage_end) : "");
  $("dataset-days").innerHTML = '<p class="muted">Loading daily export files…</p>';
  $("dataset-columns").innerHTML = (s.columns || []).length
    ? '<table class="data-table"><thead><tr><th>Field</th><th>Type</th><th>Fill</th></tr></thead><tbody>' +
      s.columns.map((c) => "<tr><td><strong>" + esc(c.name) + '</strong></td><td><code style="font-family:var(--font-mono);font-size:10.5px;color:var(--muted)">' + esc(c.type || "") + '</code></td><td class="nowrap">' + esc(c.fill || "—") + "</td></tr>").join("") +
      "</tbody></table>"
    : '<div class="empty-box">No schema columns reported.</div>';
}

function renderDatasetDays(res) {
  const days = res.data || [];
  if (!days.length) {
    $("dataset-days").innerHTML = '<div class="empty-box">No daily exports have been written yet.</div>';
    return;
  }
  const rows = days.map((d) => {
    const files = Array.isArray(d.files) ? d.files : [];
    const buttons = files.map((file) => {
      const ext = file.includes(".") ? file.split(".").pop() : file;
      return '<button type="button" class="table-action" data-download-kind="day" data-download-day="' + esc(d.day) + '" data-download-format="' + esc(ext) + '">' + esc(ext.toUpperCase()) + "</button>";
    }).join(" ");
    return "<tr><td><strong>" + esc(shortDate(d.day) || d.day) + '</strong><div class="muted" style="font-family:var(--font-mono);font-size:9.5px;margin-top:2px">' + esc(d.day) + "</div></td>" +
      '<td class="nowrap">' + esc(fmtInt(d.rows)) + " rows</td>" +
      '<td class="nowrap"><span class="pill ' + (d.finalized ? "good" : "warn") + '">' + (d.finalized ? "Finalized" : "Provisional") + "</span></td>" +
      '<td><div style="display:flex;gap:5px;flex-wrap:wrap">' + (buttons || '<span class="muted">No files</span>') + "</div></td></tr>";
  }).join("");
  $("dataset-days").innerHTML = '<table class="data-table"><thead><tr><th>Day</th><th>Rows</th><th>Status</th><th>Files</th></tr></thead><tbody>' + rows + "</tbody></table>";
}

async function loadDataset() {
  state.datasetLoaded = true;
  $("dataset-meta").textContent = "Loading dataset…";
  const [summaryRes, daysRes] = await Promise.allSettled([api("/v1/dataset"), api("/v1/dataset/days")]);
  if (summaryRes.status === "rejected") {
    $("dataset-meta").textContent = "Dataset unavailable";
    $("dataset-cards").innerHTML = errorHtml(summaryRes.reason);
    $("dataset-links").innerHTML = "";
    $("dataset-columns").innerHTML = "";
    $("dataset-days").innerHTML = "";
    return;
  }
  state.datasetSummary = summaryRes.value;
  renderDatasetSummary(summaryRes.value);
  if (daysRes.status === "fulfilled") renderDatasetDays(daysRes.value);
  else $("dataset-days").innerHTML = errorHtml(daysRes.reason);
}

async function downloadExport(button) {
  const fmt = button.dataset.downloadFormat || "parquet";
  const kind = button.dataset.downloadKind || "all";
  const day = button.dataset.downloadDay || "";
  const params = new URLSearchParams({ format: fmt });
  if (kind === "day" && day) params.set("day", day);
  if ($("dataset-provenance").checked) params.set("include_provenance", "true");
  const endpoint = kind === "day" ? "/v1/export" : "/v1/export/slice";
  const original = button.innerHTML;
  button.disabled = true;
  button.textContent = "Preparing…";
  try {
    const headers = {};
    const key = apiKey();
    if (key) headers["x-api-key"] = key;
    const res = await fetch(endpoint + "?" + params.toString(), { headers: headers });
    if (!res.ok) {
      if (res.status === 401 || res.status === 403) throw new Error("Dataset downloads need a valid API key with datasets:read access.");
      let detail = "";
      try { const data = await res.json(); detail = data && data.error && data.error.message ? ": " + data.error.message : ""; } catch (err) { /* ignore */ }
      throw new Error("Download failed (" + res.status + ")" + detail);
    }
    const blob = await res.blob();
    let name = "roledex-" + (day || "all") + "." + fmt;
    const disposition = res.headers.get("content-disposition") || "";
    const match = /filename\*?=(?:UTF-8'')?"?([^";]+)"?/i.exec(disposition);
    if (match && match[1]) { try { name = decodeURIComponent(match[1]); } catch (err) { name = match[1]; } }
    const objUrl = URL.createObjectURL(blob);
    const a = document.createElement("a");
    a.href = objUrl; a.download = name; document.body.appendChild(a); a.click(); a.remove();
    setTimeout(() => URL.revokeObjectURL(objUrl), 1500);
    toast("Downloaded " + name + ($("dataset-provenance").checked ? " (with provenance)" : ""));
  } catch (err) {
    toast(err.message || "Download failed.", true);
  } finally {
    button.disabled = false;
    button.innerHTML = original;
  }
}

/* Stats & governance */
async function loadStats() {
  state.statsLoaded = true;
  const [statsRes, qualityRes, statusRes] = await Promise.allSettled([api("/v1/stats"), api("/v1/quality"), api("/v1/status")]);
  if (statsRes.status === "rejected") {
    $("stat-cards").innerHTML = errorHtml(statsRes.reason);
    $("stat-run").textContent = "Unavailable";
    $("stat-countries").innerHTML = "";
    $("stat-companies").innerHTML = "";
    $("stat-skills").innerHTML = "";
    $("stat-fill").innerHTML = "";
  } else {
    const s = statsRes.value;
    const status = statusRes.status === "fulfilled" ? statusRes.value : null;
    if (status && status.last_run) {
      $("stat-run").textContent = (status.scheduler && status.scheduler.running ? "Scheduler running" : "Scheduler idle") + " · last collection " + timeAgo(status.last_run.finished_at);
    } else if (s.last_run) {
      $("stat-run").textContent = "Last collection " + timeAgo(s.last_run.finished_at);
    } else {
      $("stat-run").textContent = "No collection run recorded";
    }
    $("stat-cards").innerHTML = [
      kpiCard({ label: "Active roles", icon: "i-briefcase", value: fmtInt(s.active_jobs), accent: true, sub: '<span class="pill good">+' + fmtInt(s.new_jobs_7d) + " in 7d</span> in the active index" }),
      kpiCard({ label: "Employers", icon: "i-building", value: fmtInt(s.companies), sub: esc(fmtInt((s.by_country || []).length) + " tracked markets") }),
      kpiCard({ label: "Salary disclosed", icon: "i-money", value: fmtInt(s.active_with_salary), sub: '<span class="pill sky">' + fmtDecimal(s.salary_share) + "%</span> of active roles show pay" }),
      kpiCard({ label: "Roles indexed", icon: "i-database", value: fmtInt(s.total_jobs), sub: esc(fmtInt(s.closed_jobs || 0) + " closed total · " + fmtInt(s.new_jobs_24h) + " new in 24h") }),
    ].join("");
    const countryRows = (s.by_country || []).map((r) => ({ label: countryName(r.country_code), value: r.jobs }));
    const companyRows = (s.top_companies || []).map((r) => ({ label: r.company_name || r.company || "Unknown", value: r.jobs }));
    const skillRows = (s.top_skills || []).map((r) => ({ label: r.skill, value: r.jobs }));
    $("stat-countries").innerHTML = barRows(countryRows);
    $("stat-companies").innerHTML = barRows(companyRows);
    $("stat-skills").innerHTML = barRows(skillRows);
    const fill = (s.fill || {});
    $("stat-fill").innerHTML = barRows(Object.entries(fill).map(([k, v]) => ({ label: humanize(k), value: v })), { format: (v) => fmtDecimal(v) + "%" });
  }
  if (qualityRes.status === "rejected") {
    $("quality-overview").innerHTML = errorHtml(qualityRes.reason);
    $("quality-methodology").innerHTML = "";
  } else {
    const q = qualityRes.value || {};
    $("quality-overview").innerHTML = qualityBlock(q);
    renderMethodology(q.methodology);
  }
}

function renderMethodology(m) {
  if (!m) { $("quality-methodology").innerHTML = '<div class="empty-box">No methodology is available yet.</div>'; return; }
  const cards = [];
  if (m.scope) cards.push(["Scope", m.scope]);
  if (m.population) cards.push(["Population", m.population]);
  if (m.sample_size_definition) cards.push(["Sample size", m.sample_size_definition]);
  if (m.fill_rate_definition) cards.push(["Fill rate", m.fill_rate_definition]);
  if (m.trends) cards.push(["Trends", m.trends]);
  (m.notes || []).forEach((note) => cards.push(["Note", note]));
  $("quality-methodology").innerHTML = cards.map(([title, body], i) =>
    '<div class="method-card"><h4>' + esc(title) + (i > 3 ? " " + (i - 3) : "") + "</h4><p>" + esc(body) + "</p></div>"
  ).join("");
}

function policyDays(value) {
  const n = Number(value);
  return Number.isFinite(n) && n > 0 ? n + " day" + (n === 1 ? "" : "s") : "Disabled";
}

function policyItem(label, value) {
  return '<div class="policy-item"><span>' + esc(label) + "</span><strong>" + esc(value) + "</strong></div>";
}

function summarizeCounts(counts) {
  if (!counts || typeof counts !== "object") return "No counts recorded";
  const parts = Object.entries(counts).filter(([, v]) => Number(v) > 0).map(([k, v]) => humanize(k) + ": " + fmtInt(v));
  return parts.length ? parts.join(" · ") : "No matching data";
}

function renderRetention(r) {
  const config = r || {};
  const last = r && r.last_run;
  $("governance-status").innerHTML =
    '<div class="governance-policy">' +
      policyItem("Jobs cutoff", policyDays(config.job_retention_days)) +
      policyItem("Job events", policyDays(config.job_event_retention_days)) +
      policyItem("Webhook deliveries", policyDays(config.webhook_delivery_retention_days)) +
      policyItem("Exports", policyDays(config.export_retention_days)) +
      policyItem("Scheduler interval", (Number(config.retention_interval_minutes) || 0) + " min") +
    "</div>" +
    (last
      ? '<p class="panel-sub" style="margin-bottom:4px"><span class="pill good">Last run</span> ' + esc(shortDate(last.created_at)) + " · " + esc(last.actor || "operator") +
        " · " + esc(summarizeCounts(last.counts)) + "</p>"
      : '<p class="panel-sub" style="margin-bottom:4px">No retention run has been recorded yet. Retention cutoffs are disabled unless configured by the operator.</p>');
}

function renderAuditLog(res) {
  const rows = res.data || [];
  if (!rows.length) {
    $("deletion-audit").innerHTML = '<div class="empty-state compact"><p class="muted">No deletion activity has been recorded.</p></div>';
    return;
  }
  const body = rows.map((a) => {
    const actionLabel = a.action === "retention" ? "Retention run" : a.action === "delete_range" ? "Range deletion" : humanize(a.action || "action");
    const range = a.date_from || a.date_to ? [a.date_from || "beginning", a.date_to || "latest"].join(" → ") : "Configured cutoffs";
    const details = a.details && a.details.criteria ? ' title="' + esc(a.details.criteria) + '"' : "";
    return "<tr><td class=\"nowrap muted\">" + esc(shortDate(a.created_at)) + "</td>" +
      "<td><strong>" + esc(actionLabel) + "</strong></td>" +
      '<td class="nowrap">' + esc(range) + "</td>" +
      '<td class="nowrap">' + esc(a.actor || "—") + "</td>" +
      "<td" + details + ">" + esc(summarizeCounts(a.counts)) + "</td></tr>";
  }).join("");
  $("deletion-audit").innerHTML = '<table class="data-table"><thead><tr><th>When</th><th>Action</th><th>Range</th><th>Actor</th><th>Result</th></tr></thead><tbody>' + body + "</tbody></table>";
}

async function loadGovernance() {
  state.governanceLoaded = true;
  $("governance-status").innerHTML = '<span class="muted" style="font-size:12px">Loading retention policy…</span>';
  $("deletion-audit").innerHTML = '<p class="muted">Loading audit log…</p>';
  const [retRes, auditRes] = await Promise.allSettled([api("/v1/retention"), api("/v1/deletions?limit=20&offset=0")]);
  if (retRes.status === "fulfilled") renderRetention(retRes.value);
  else $("governance-status").innerHTML = errorHtml(retRes.reason);
  if (auditRes.status === "fulfilled") renderAuditLog(auditRes.value);
  else $("deletion-audit").innerHTML = errorHtml(auditRes.reason);
}

async function runRetention(event) {
  event.preventDefault();
  const actor = $("retention-actor").value.trim();
  if (!window.confirm("Apply the configured retention policy now? Data past the configured cutoffs will be permanently deleted.")) return;
  const btn = event.currentTarget.querySelector('button[type="submit"]');
  if (btn) btn.disabled = true;
  try {
    const r = await api("/v1/retention/run", { method: "POST", body: JSON.stringify({ actor: actor || null }) });
    const counts = r && r.counts ? r.counts : (r && r.deleted ? r.deleted : null);
    toast("Retention run completed" + (counts ? ": " + summarizeCounts(counts) : ""));
    loadGovernance();
    loadStats();
  } catch (err) {
    toast(err.message, true);
  } finally {
    if (btn) btn.disabled = false;
  }
}

async function deleteRange(event) {
  event.preventDefault();
  const from = $("delete-from").value, to = $("delete-to").value, actor = $("delete-actor").value.trim();
  if (!from && !to) { toast("Choose a start date, an end date, or both.", true); return; }
  if (from && to && from > to) { toast("The start date must be on or before the end date.", true); return; }
  const range = [from || "the beginning", to || "now"].join(" → ");
  if (!window.confirm("Delete indexed data first seen from " + range + "? Jobs and their related provenance, events, leads and saved records will be permanently removed. This cannot be undone.")) return;
  const btn = event.currentTarget.querySelector('button[type="submit"]');
  if (btn) btn.disabled = true;
  try {
    const body = { actor: actor || null };
    if (from) body.date_from = from;
    if (to) body.date_to = to;
    const r = await api("/v1/deletions", { method: "POST", body: JSON.stringify(body) });
    toast("Range deletion completed: " + summarizeCounts(r && r.counts));
    $("delete-from").value = ""; $("delete-to").value = "";
    loadGovernance();
    loadStats();
  } catch (err) {
    toast(err.message, true);
  } finally {
    if (btn) btn.disabled = false;
  }
}

/* Event wiring and boot */
function isTypingTarget(el) {
  if (!el || !el.tagName) return false;
  const tag = el.tagName.toLowerCase();
  return tag === "input" || tag === "textarea" || tag === "select" || el.isContentEditable;
}

function wireGlobalEvents() {
  document.addEventListener("click", (event) => {
    const target = event.target;
    if (!target || !target.closest) return;
    const goto = target.closest("[data-goto]");
    if (goto) { switchTab(goto.dataset.goto); return; }
    const tab = target.closest(".tab[data-tab]");
    if (tab) { switchTab(tab.dataset.tab); return; }
    const skill = target.closest("[data-skill]");
    if (skill) { applyJobQuickFilter({ skill: skill.dataset.skill }); return; }
    const openKey = target.closest("[data-open-key]");
    if (openKey) { openKeyDialog(); return; }
    const job = target.closest("[data-job-id]");
    if (job) { openJob(Number(job.dataset.jobId)); return; }
  });

  document.addEventListener("keydown", (event) => {
    if (event.key === "Escape") {
      const dialog = $("key-dialog");
      if (dialog && dialog.open) { closeKeyDialog(); return; }
      if ($("sidebar") && $("sidebar").classList.contains("open")) { closeSidebar(); return; }
      const layout = document.querySelector(".jobs-layout.detail-open");
      if (layout && window.innerWidth <= 1350) { layout.classList.remove("detail-open"); return; }
      const companyLayout = document.querySelector(".split-layout.company-detail-open");
      if (companyLayout) { companyLayout.classList.remove("company-detail-open"); return; }
      return;
    }
    if (event.key === "/" && !isTypingTarget(event.target) && !event.metaKey && !event.ctrlKey && !event.altKey) {
      const dialog = $("key-dialog");
      if (dialog && dialog.open) return;
      event.preventDefault();
      $("quick-q").focus();
      $("quick-q").select();
      return;
    }
    if (event.key === "Enter" || event.key === " ") {
      const card = event.target.closest ? event.target.closest(".job-card, .person-card") : null;
      if (card && event.target === card) { event.preventDefault(); card.click(); }
    }
  });

  $("nav-toggle").addEventListener("click", () => {
    if ($("sidebar").classList.contains("open")) closeSidebar(); else openSidebar();
  });
  $("sidebar-scrim").addEventListener("click", closeSidebar);
  $("theme-toggle").addEventListener("click", toggleTheme);
  $("key-button").addEventListener("click", openKeyDialog);
  $("key-close").addEventListener("click", closeKeyDialog);
  $("key-form").addEventListener("submit", saveKeyFromForm);
  $("key-clear").addEventListener("click", () => { $("api-key").value = ""; $("api-key").focus(); });
  $("key-toggle").addEventListener("click", () => {
    const input = $("api-key");
    const show = input.type === "password";
    input.type = show ? "text" : "password";
    $("key-toggle").textContent = show ? "Hide" : "Show";
  });
  $("key-dialog").addEventListener("click", (event) => {
    if (event.target === $("key-dialog")) closeKeyDialog();
  });
  $("quick-search").addEventListener("submit", (event) => {
    event.preventDefault();
    const q = $("quick-q").value.trim();
    resetJobFilters();
    if (q) $("f-q").value = q;
    switchTab("search", { load: false });
    runSearch(1);
    $("quick-q").blur();
  });
}

function wireOverviewEvents() {
  $("atlas-node-list").addEventListener("click", (event) => {
    const btn = event.target.closest("[data-atlas-node]");
    if (btn) selectAtlasNode(btn.dataset.atlasNode);
  });
  $("atlas-selection").addEventListener("click", handleAtlasAction);
  $("atlas-toolbar").addEventListener("click", (event) => {
    const btn = event.target.closest("button[id]");
    if (btn) handleAtlasToolbar(btn.id);
  });
}

function wireJobsEvents() {
  $("search-form").addEventListener("submit", (event) => {
    event.preventDefault();
    runSearch(1);
  });
  $("search-form").addEventListener("change", (event) => {
    if (event.target.matches("select, input[type=checkbox]")) runSearch(1);
  });
  $("filters-reset").addEventListener("click", () => { resetJobFilters(); runSearch(1); });
  $("active-filters").addEventListener("click", (event) => {
    const chip = event.target.closest("[data-clear-filter]");
    if (chip) clearFilter(chip.dataset.clearFilter);
  });
  $("results").addEventListener("click", (event) => {
    const reset = event.target.closest("[data-clear-filter]");
    if (reset) clearFilter(reset.dataset.clearFilter);
  });
  $("pager").addEventListener("click", (event) => {
    if (event.target.id === "prev-page") {
      runSearch(state.page - 1);
      $("results").scrollIntoView({ block: "start", behavior: "smooth" });
    } else if (event.target.id === "next-page") {
      runSearch(state.page + 1);
      $("results").scrollIntoView({ block: "start", behavior: "smooth" });
    }
  });
  $("detail-back").addEventListener("click", () => {
    const layout = document.querySelector(".jobs-layout");
    if (layout) layout.classList.remove("detail-open");
  });
  $("detail").addEventListener("click", (event) => {
    const target = event.target;
    if (target.closest("#save-lead")) {
      const id = state.currentJob ? (state.currentJob.job_id != null ? state.currentJob.job_id : state.currentJob.id) : state.selectedJobId;
      if (id != null) saveLead(id);
      return;
    }
    const copyBtn = target.closest("#copy-job-link");
    if (copyBtn) { copyText(copyBtn.dataset.copyUrl, "Job link copied"); return; }
    const skill = target.closest("[data-skill-chip]");
    if (skill) { applyJobQuickFilter({ skill: skill.dataset.skillChip }); return; }
    const company = target.closest("[data-open-company]");
    if (company) {
      switchTab("companies");
      showCompany(company.dataset.openCompany);
      return;
    }
    const retry = target.closest("[data-retry-job]");
    if (retry) showJob(Number(retry.dataset.retryJob));
  });
}

function wireCompanyEvents() {
  $("company-form").addEventListener("submit", (event) => {
    event.preventDefault();
    loadCompanies();
  });
  ["co-hiring", "co-profiled", "co-size"].forEach((id) => {
    $(id).addEventListener("change", loadCompanies);
  });
  $("company-cards").addEventListener("click", (event) => {
    const card = event.target.closest(".company-card");
    if (card) showCompany(card.dataset.identifier);
  });
  $("company-detail-back").addEventListener("click", () => {
    const layout = $("company-detail").closest(".split-layout");
    if (layout) layout.classList.remove("company-detail-open");
  });
  $("company-detail").addEventListener("click", (event) => {
    const person = event.target.closest(".link-person");
    if (person) {
      switchTab("account");
      showPerson(person.dataset.publicId);
    }
  });
}

function wireAccountEvents() {
  const personClick = (event) => {
    const btn = event.target.closest(".link-person");
    if (btn) showPerson(btn.dataset.publicId);
  };
  $("account-connections").addEventListener("click", personClick);
  $("account-invitations").addEventListener("click", personClick);
  $("account-conversations").addEventListener("click", (event) => {
    const btn = event.target.closest(".open-convo");
    if (!btn) return;
    const row = btn.closest(".person-row");
    const nameEl = row ? row.querySelector("strong") : null;
    openConversation(btn.dataset.conversationId, nameEl ? nameEl.textContent : "");
  });
  $("people-form").addEventListener("submit", (event) => {
    event.preventDefault();
    loadPeople();
  });
  $("people-cards").addEventListener("click", (event) => {
    const card = event.target.closest(".person-card");
    if (card) showPerson(card.dataset.publicId);
  });
}

function wireWatchlistEvents() {
  $("watchlist-form").addEventListener("submit", saveWatchlist);
  $("watchlists").addEventListener("click", handleWatchlistAction);
}

function wireLeadEvents() {
  let leadsTimer = null;
  $("leads-list").addEventListener("input", () => {
    clearTimeout(leadsTimer);
    leadsTimer = setTimeout(loadLeads, 350);
  });
  $("leads-list").addEventListener("keydown", (event) => {
    if (event.key === "Enter") { event.preventDefault(); clearTimeout(leadsTimer); loadLeads(); }
  });
  $("leads-refresh").addEventListener("click", () => { clearTimeout(leadsTimer); loadLeads(); });
  $("lead-lists").addEventListener("click", (event) => {
    const chip = event.target.closest("[data-lead-list]");
    if (!chip) return;
    $("leads-list").value = chip.dataset.leadList || "";
    loadLeads();
  });
  $("leads").addEventListener("click", (event) => {
    const btn = event.target.closest("[data-lead-job]");
    if (btn && btn.dataset.leadJob) openJob(Number(btn.dataset.leadJob));
  });
}

function wireDatasetEvents() {
  const clickHandler = (event) => {
    const btn = event.target.closest("[data-download-format]");
    if (btn) downloadExport(btn);
  };
  $("dataset-links").addEventListener("click", clickHandler);
  $("dataset-days").addEventListener("click", clickHandler);
}

function wireGovernanceEvents() {
  $("governance-refresh").addEventListener("click", loadGovernance);
  $("retention-run-form").addEventListener("submit", runRetention);
  $("deletion-form").addEventListener("submit", deleteRange);
}

function initApp() {
  applyTheme(document.documentElement.dataset.theme === "light" ? "light" : "dark");
  wireGlobalEvents();
  wireOverviewEvents();
  wireJobsEvents();
  wireCompanyEvents();
  wireAccountEvents();
  wireWatchlistEvents();
  wireLeadEvents();
  wireDatasetEvents();
  wireGovernanceEvents();
  checkHealth();

  const initialHash = (location.hash || "").replace(/^#/, "");
  const initialTab = VIEW_META[initialHash] ? initialHash : "overview";
  switchTab(initialTab, { updateHash: false });
  if (initialTab !== "overview") refreshLeadCount();

  window.addEventListener("hashchange", () => {
    const next = (location.hash || "").replace(/^#/, "");
    if (VIEW_META[next] && next !== state.tab) switchTab(next, { updateHash: false });
  });
}

if (document.readyState === "loading") document.addEventListener("DOMContentLoaded", initApp);
else initApp();
