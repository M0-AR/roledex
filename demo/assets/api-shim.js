(function () {
  "use strict";

  const nativeFetch = window.fetch.bind(window);
  const scriptUrl = new URL(document.currentScript.src, location.href);
  const assetBase = new URL(".", scriptUrl);

  const nowIso = () => new Date().toISOString().replace(/\.\d{3}Z$/, "Z");
  const clone = (value) => JSON.parse(JSON.stringify(value));
  const lower = (value) => String(value == null ? "" : value).toLowerCase();

  let db = null;
  let downloadIndex = {};

  const ready = (async () => {
    const [snapshotRes, downloadsRes] = await Promise.all([
      nativeFetch(new URL("snapshot.json", assetBase)),
      nativeFetch(new URL("downloads.json", assetBase)),
    ]);
    if (!snapshotRes.ok) throw new Error("snapshot.json is missing");
    db = await snapshotRes.json();
    for (const key of ["accounts", "connections", "invitations", "conversations", "watchlists", "lead_lists", "leads"]) {
      if (db[key] && !Array.isArray(db[key])) db[key] = Array.isArray(db[key].data) ? db[key].data : [];
    }
    downloadIndex = downloadsRes.ok ? await downloadsRes.json() : {};
  })();

  function jsonResponse(body, status) {
    return new Response(JSON.stringify(body), {
      status: status || 200,
      headers: { "Content-Type": "application/json; charset=utf-8", "Cache-Control": "no-store", "X-Credits-Remaining": "unlimited" },
    });
  }

  function errorResponse(status, code, message) {
    return jsonResponse({ error: { code, message, type: status >= 500 ? "server_error" : "invalid_request_error" } }, status);
  }

  function clampInt(value, fallback, minimum, maximum) {
    const parsed = Number.parseInt(value == null ? "" : String(value), 10);
    if (!Number.isFinite(parsed)) return fallback;
    return Math.max(minimum, Math.min(maximum, parsed));
  }

  function listWindow(rows, params, defaultLimit, maximum) {
    const limit = clampInt(params.get("limit"), defaultLimit, 1, maximum);
    const requestedPage = Number.parseInt(params.get("page") || "", 10);
    let offset = Number.parseInt(params.get("offset") || "0", 10);
    if (!Number.isFinite(offset) || offset < 0) offset = 0;
    if (Number.isFinite(requestedPage) && requestedPage > 1) offset = (requestedPage - 1) * limit;
    offset = Math.floor(offset / limit) * limit;
    return { limit, offset, page: Math.floor(offset / limit) + 1, rows: rows.slice(offset, offset + limit) };
  }

  function pagedResponse(rows, params, defaultLimit, maximum) {
    const windowed = listWindow(rows, params, defaultLimit, maximum);
    return { total: rows.length, page: windowed.page, limit: windowed.limit, data: windowed.rows };
  }

  function listJob(job) {
    const out = Object.assign({}, job);
    delete out.description;
    delete out.description_html;
    delete out.provenance;
    return out;
  }

  function matchesText(value, tokens) {
    const haystack = lower(value);
    return tokens.every((token) => haystack.includes(token));
  }

  function jobHaystack(job) {
    return [
      job.title,
      job.company_name,
      job.location,
      job.skills && job.skills.join(" "),
      job.description,
    ].filter(Boolean).join(" ");
  }

  function scoreJob(job, tokens) {
    if (!tokens.length) return 0;
    const title = lower(job.title);
    const company = lower(job.company_name);
    const skillText = lower((job.skills || []).join(" "));
    const description = lower(job.description);
    let score = 0;
    for (const token of tokens) {
      if (title.includes(token)) score += 8;
      if (company.includes(token)) score += 2;
      if (skillText.includes(token)) score += 4;
      if (description.includes(token)) score += 1;
    }
    return score;
  }

  function normalizeWorkplace(value) {
    const key = lower(value).trim();
    if (key === "onsite" || key === "on_site" || key === "on site") return "on-site";
    return key;
  }

  function searchJobs(params) {
    const includeClosed = params.get("include_closed") === "1";
    let rows = db.jobs.filter((job) => includeClosed || !job.closed_at);

    const company = (params.get("company") || "").trim();
    if (company) {
      if (/^\d+$/.test(company)) {
        rows = rows.filter((job) => String(job.company_id) === company);
      } else {
        const needle = lower(company);
        rows = rows.filter((job) => lower(job.company_slug) === needle || lower(job.company_name).includes(needle));
      }
    }

    const countries = (params.getAll("country") || []).join(",").split(",").map((c) => c.trim().toUpperCase()).filter(Boolean);
    if (countries.length) rows = rows.filter((job) => countries.includes(String(job.country_code || "").toUpperCase()));

    const seniority = lower(params.get("seniority"));
    if (seniority) rows = rows.filter((job) => lower(job.seniority) === seniority);

    const employment = lower(params.get("employment"));
    if (employment) rows = rows.filter((job) => lower(job.employment_type) === employment);

    const workplace = normalizeWorkplace(params.get("workplace") || "");
    if (workplace) rows = rows.filter((job) => normalizeWorkplace(job.workplace_type) === workplace);

    const posted = lower(params.get("posted"));
    const postedDays = { "24h": 1, "3d": 3, "7d": 7, "30d": 30 }[posted];
    if (postedDays) {
      const cutoff = new Date(Date.now() - postedDays * 86400000).toISOString().slice(0, 10);
      rows = rows.filter((job) => String(job.posted_at || "") >= cutoff);
    }

    if (params.get("salary") === "1") {
      rows = rows.filter((job) => job.salary_min != null || job.salary_annual_usd_min != null);
    }

    const skills = (params.get("skills") || "").split(",").map((s) => lower(s).trim()).filter(Boolean);
    for (const skill of skills) {
      rows = rows.filter((job) => (job.skills || []).some((item) => lower(item) === skill));
    }

    const query = (params.get("q") || "").trim();
    const tokens = (query.match(/[A-Za-z0-9_]+/g) || []).map((token) => lower(token));
    if (tokens.length) rows = rows.filter((job) => matchesText(jobHaystack(job), tokens));

    const sort = lower(params.get("sort") || "relevance");
    const byPosted = (a, b) => String(b.posted_at || "").localeCompare(String(a.posted_at || "")) || Number(b.job_id) - Number(a.job_id);
    const scored = new Map(tokens.length ? rows.map((job) => [job.job_id, scoreJob(job, tokens)]) : []);
    const sorted = rows.slice();
    if (sort === "newest") sorted.sort(byPosted);
    else if (sort === "salary") {
      sorted.sort((a, b) => {
        const aMax = a.salary_annual_usd_max != null ? a.salary_annual_usd_max : (a.salary_annual_usd_min != null ? a.salary_annual_usd_min : -1);
        const bMax = b.salary_annual_usd_max != null ? b.salary_annual_usd_max : (b.salary_annual_usd_min != null ? b.salary_annual_usd_min : -1);
        return bMax - aMax || byPosted(a, b);
      });
    } else if (sort === "applicants") {
      sorted.sort((a, b) => {
        const aCount = a.applicant_count != null ? a.applicant_count : Number.MAX_SAFE_INTEGER;
        const bCount = b.applicant_count != null ? b.applicant_count : Number.MAX_SAFE_INTEGER;
        return aCount - bCount || byPosted(a, b);
      });
    } else if (tokens.length) {
      sorted.sort((a, b) => (scored.get(b.job_id) - scored.get(a.job_id)) || (Number(b.quality_score || 0) - Number(a.quality_score || 0)) || byPosted(a, b));
    } else {
      sorted.sort((a, b) => (Number(b.quality_score || 0) - Number(a.quality_score || 0)) || byPosted(a, b));
    }

    const windowed = listWindow(sorted, params, 25, 50);
    return {
      total: sorted.length,
      total_capped: false,
      page: windowed.page,
      limit: windowed.limit,
      data: windowed.rows.map(listJob),
    };
  }

  function findCompany(identifier) {
    const needle = decodeURIComponent(String(identifier || "")).trim();
    const key = needle.toLowerCase();
    const fromList = db.companies.find((c) => lower(c.slug) === key || lower(c.name) === key || String(c.id) === needle);
    if (fromList) return fromList;
    const details = Object.values(db.company_details || {});
    return details.find((c) => lower(c.slug) === key || lower(c.name) === key || String(c.id) === needle) || null;
  }

  function searchCompanies(params) {
    let rows = db.companies.slice();
    const q = lower(params.get("q") || "").trim();
    if (q) rows = rows.filter((c) => lower(c.name).includes(q) || lower(c.slug).includes(q));
    const industry = lower(params.get("industry") || "").trim();
    if (industry) rows = rows.filter((c) => lower(c.industry).includes(industry));
    const countries = (params.getAll("country") || []).join(",").split(",").map((c) => c.trim().toUpperCase()).filter(Boolean);
    if (countries.length) {
      rows = rows.filter((c) => countries.includes(String((c.headquarters || {}).country_code || "").toUpperCase()));
    }
    const sizeRaw = params.get("size");
    if (sizeRaw) {
      const size = Number.parseInt(sizeRaw, 10);
      if (Number.isFinite(size)) {
        rows = rows.filter((c) => Number((c.size || {}).max || (c.size || {}).min || c.size_max || c.size_min || 0) >= size);
      }
    }
    if (params.get("hiring") === "1") {
      const cutoff = new Date(Date.now() - 30 * 86400000).toISOString().slice(0, 19) + "Z";
      rows = rows.filter((c) => Number(c.open_jobs || 0) > 0 || Number(c.jobs_last_30_days || 0) > 0 || (c.last_job_seen_at && c.last_job_seen_at >= cutoff));
    }
    if (params.get("profiled") === "1") rows = rows.filter((c) => Boolean(c.profile_fetched_at));
    rows.sort((a, b) => Number(b.open_jobs || 0) - Number(a.open_jobs || 0) || lower(a.name).localeCompare(lower(b.name)));
    return pagedResponse(rows, params, 25, 50);
  }

  function companyKey(company) {
    if (!company) return null;
    const details = db.company_details || {};
    if (company.slug && details[company.slug]) return company.slug;
    if (details[String(company.id)]) return String(company.id);
    return Object.keys(details).find((key) => lower(details[key].name) === lower(company.name)) || null;
  }

  function companyJobs(company) {
    return db.jobs
      .filter((job) => !job.closed_at && lower(job.company_slug) === lower(company.slug))
      .sort((a, b) => String(b.posted_at || "").localeCompare(String(a.posted_at || "")) || Number(b.job_id) - Number(a.job_id))
      .slice(0, 25)
      .map(listJob);
  }

  function getCompanyDetail(identifier) {
    const company = findCompany(identifier);
    if (!company) return null;
    const key = companyKey(company);
    const detail = Object.assign({}, (key && db.company_details[key]) || company);
    return { company: detail, jobs: companyJobs(detail) };
  }

  function searchPeople(params) {
    let rows = db.people.slice();
    const q = lower(params.get("q") || "").trim();
    if (q) {
      rows = rows.filter((p) => [p.name, p.headline, p.company_name, p.location].some((v) => lower(v).includes(q)));
    }
    return pagedResponse(rows, params, 25, 50);
  }

  function computeLeadLists() {
    return db.lead_lists
      .map((list) => Object.assign({}, list, { lead_count: db.leads.filter((lead) => lead.list_id === list.id || lead.list_name === list.name).length }))
      .sort((a, b) => Number(a.id) - Number(b.id));
  }

  function listLeads(params) {
    let rows = db.leads.slice();
    const listId = params.get("list_id");
    const listName = params.get("list_name");
    if (listId) rows = rows.filter((lead) => String(lead.list_id) === String(listId));
    else if (listName) rows = rows.filter((lead) => lead.list_name === listName);
    const leadType = params.get("lead_type");
    if (leadType) rows = rows.filter((lead) => (lead.lead_type || "job") === leadType);
    rows.sort((a, b) => String(b.created_at || "").localeCompare(String(a.created_at || "")) || Number(b.id) - Number(a.id));
    return pagedResponse(rows, params, 50, 200);
  }

  function ensureLeadList(name) {
    const clean = String(name || "").trim() || "default";
    let list = db.lead_lists.find((item) => item.name === clean);
    if (!list) {
      list = { id: Math.max(0, ...db.lead_lists.map((item) => Number(item.id) || 0)) + 1, name: clean, created_at: nowIso(), lead_count: 0 };
      db.lead_lists.push(list);
    }
    return list;
  }

  function saveLead(body) {
    const jobId = Number(body.job_id);
    const job = db.jobs.find((item) => Number(item.job_id) === jobId);
    if (!job) return { status: 404, body: { error: { code: "not_found", message: "job " + jobId + " not found" } } };
    const list = ensureLeadList(body.list_name);
    let lead = db.leads.find((item) => Number(item.job_id) === jobId && item.list_id === list.id);
    if (lead) {
      lead.note = body.note || null;
    } else {
      lead = {
        id: Math.max(0, ...db.leads.map((item) => Number(item.id) || 0)) + 1,
        lead_type: "job",
        type: "job",
        job_id: jobId,
        target_id: String(jobId),
        list_id: list.id,
        note: body.note || null,
        created_at: nowIso(),
        list_name: list.name,
        title: job.title,
        subtitle: job.company_name,
        company_name: job.company_name,
        location: job.location,
        country_code: job.country_code,
        posted_at: job.posted_at,
        closed_at: job.closed_at,
        url: job.url || "https://www.linkedin.com/jobs/view/" + jobId,
        data: null,
      };
      db.leads.unshift(lead);
    }
    return { status: 201, body: Object.assign({}, lead, { job_id: jobId, list_name: list.name }) };
  }

  function watchlistMatches(watchlist) {
    const params = new URLSearchParams();
    const keywords = String(watchlist.keywords || "").split(",").map((part) => part.trim()).filter(Boolean);
    if (keywords.length) params.set("q", keywords.join(" "));
    const filters = watchlist.filters || {};
    if (filters.posted) params.set("posted", filters.posted);
    if (filters.workplace) params.set("workplace", filters.workplace);
    if (filters.employment) params.set("employment", filters.employment);
    const location = lower(watchlist.location || "");
    let rows = searchJobs(params).data.map(listItemToJob);
    if (location.includes("united states") || location === "us") rows = rows.filter((job) => job.country_code === "US");
    else if (location.includes("germany") || location === "de") rows = rows.filter((job) => job.country_code === "DE");
    else if (location && location !== "worldwide") rows = rows.filter((job) => lower(job.location).includes(location));
    return rows;
  }

  function listItemToJob(item) {
    return db.jobs.find((job) => Number(job.job_id) === Number(item.job_id)) || item;
  }

  function findConversation(id) {
    return db.conversations.find((item) => String(item.id) === String(id));
  }

  function makeAudit(action, actor, from, to, counts, details) {
    const stamp = nowIso();
    const row = {
      id: Math.max(0, ...[db.retention.last_run && db.retention.last_run.id ? [db.retention.last_run.id] : [], ...(db.deletions.data || []).map((a) => Number(a.id) || 0)]) + 1,
      action,
      actor: actor || "operator",
      date_from: from || null,
      date_to: to || null,
      counts,
      files: [],
      details: details || {},
      created_at: stamp,
    };
    db.deletions.data.unshift(row);
    db.deletions.total = db.deletions.data.length;
    return row;
  }

  function csvCell(value) {
    if (value == null) return "";
    if (typeof value === "object") value = JSON.stringify(value);
    const text = String(value);
    return /[",\r\n]/.test(text) ? '"' + text.replace(/"/g, '""') + '"' : text;
  }

  function exportRows(day) {
    if (!day) return db.jobs.slice();
    return db.jobs.filter((job) => String(job.first_seen_at || "").slice(0, 10) === day);
  }

  function buildDelimited(format, day, includeProvenance) {
    const rows = exportRows(day);
    if (format === "jsonl") {
      return rows.map((job) => JSON.stringify(job)).join("\n") + (rows.length ? "\n" : "");
    }
    const columns = ((db.dataset && db.dataset.columns) || []).map((column) => column.name);
    const header = columns.concat(includeProvenance ? ["provenance_json"] : []);
    const lines = [header.join(",")];
    for (const job of rows) {
      const cells = columns.map((column) => csvCell(job[column]));
      if (includeProvenance) cells.push(csvCell(job.provenance || null));
      lines.push(cells.join(","));
    }
    return lines.join("\n") + "\n";
  }

  async function exportResponse(url, params) {
    const format = lower(params.get("format") || "parquet") || "parquet";
    if (!["parquet", "csv", "jsonl"].includes(format)) return errorResponse(422, "validation_error", "format must be parquet, csv or jsonl");
    const day = url.pathname === "/v1/export" ? (params.get("day") || "") : "";
    const includeProvenance = params.get("include_provenance") === "true" || params.get("include_provenance") === "1";
    const label = day || "all";
    if (format === "parquet") {
      const days = Object.keys(downloadIndex).sort();
      const entry = downloadIndex[day] || downloadIndex[days[days.length - 1]];
      const variant = entry && (includeProvenance ? entry.provenance : entry.base);
      if (!variant) return errorResponse(404, "not_found", "No parquet export is bundled with this demo.");
      const res = await nativeFetch(new URL("../downloads/" + variant.file, assetBase));
      if (!res.ok) return errorResponse(404, "not_found", "No parquet export is bundled with this demo.");
      const blob = await res.blob();
      return new Response(blob, {
        status: 200,
        headers: {
          "Content-Type": "application/vnd.apache.parquet",
          "Content-Disposition": 'attachment; filename="roledex-' + label + (includeProvenance ? "-provenance" : "") + '.parquet"',
        },
      });
    }
    const text = buildDelimited(format, day, includeProvenance);
    return new Response(text, {
      status: 200,
      headers: {
        "Content-Type": format === "csv" ? "text/csv; charset=utf-8" : "application/x-ndjson; charset=utf-8",
        "Content-Disposition": 'attachment; filename="roledex-' + label + (includeProvenance ? "-provenance" : "") + "." + format + '"',
      },
    });
  }

  async function route(url, method, body) {
    const path = url.pathname.replace(/\/+$/, "") || "/";
    const params = url.searchParams;

    if (path === "/health") {
      return jsonResponse(Object.assign({}, db.health, { time: nowIso() }));
    }
    if (path === "/v1/status") return jsonResponse(Object.assign({}, db.status, { time: nowIso() }));
    if (path === "/v1/stats") return jsonResponse(db.stats);
    if (path === "/v1/quality") return jsonResponse(db.quality);
    if (path === "/v1/dataset") return jsonResponse(db.dataset);
    if (path === "/v1/dataset/days") return jsonResponse(db.dataset_days);

    if (path === "/v1/jobs" && method === "GET") return jsonResponse(searchJobs(params));
    if (/^\/v1\/jobs\/\d+$/.test(path) && method === "GET") {
      const id = Number(path.split("/").pop());
      const job = db.jobs.find((item) => Number(item.job_id) === id);
      return job ? jsonResponse(job) : errorResponse(404, "not_found", "job " + id + " not found");
    }

    if (path === "/v1/companies" && method === "GET") return jsonResponse(searchCompanies(params));
    const companyMatch = path.match(/^\/v1\/companies\/([^/]+)(?:\/(employees|posts|follow))?$/);
    if (companyMatch) {
      const identifier = companyMatch[1];
      const action = companyMatch[2] || "";
      const company = findCompany(identifier);
      if (!company) return errorResponse(404, "not_found", "company " + identifier + " not found");
      const key = companyKey(company);
      if (!action && method === "GET") return jsonResponse(getCompanyDetail(company.slug || company.id || identifier));
      if (action === "follow" && method === "POST") return jsonResponse({ following: true, company: company.name, company_id: company.slug || company.id || null });
      if (action === "employees" && method === "GET") {
        const rows = ((key && db.company_employees[key]) || []).slice();
        return jsonResponse(Object.assign({ company_id: -1 }, pagedResponse(rows, params, 25, 50)));
      }
      if (action === "posts" && method === "GET") {
        const rows = ((key && db.company_posts[key]) || []).slice();
        return jsonResponse(Object.assign({ company_id: -1 }, pagedResponse(rows, params, 10, 50)));
      }
    }

    if (path === "/v1/people" && method === "GET") return jsonResponse(searchPeople(params));
    const personMatch = path.match(/^\/v1\/people\/([^/]+)(?:\/(posts))?$/);
    if (personMatch && method === "GET") {
      const pid = decodeURIComponent(personMatch[1]);
      const person = db.people_details[pid] || db.people.find((p) => p.public_id === pid || p.id === pid);
      if (!person) return errorResponse(404, "not_found", "person " + pid + " not found");
      if (personMatch[2] === "posts") return jsonResponse(pagedResponse((db.people_posts[pid] || []).slice(), params, 10, 50));
      return jsonResponse(person);
    }

    if (path === "/v1/leads" && method === "GET") return jsonResponse(listLeads(params));
    if (path === "/v1/leads" && method === "POST") {
      const result = saveLead(body || {});
      return jsonResponse(result.body, result.status);
    }
    if (path === "/v1/lead-lists" && method === "GET") return jsonResponse({ data: computeLeadLists() });
    if (path === "/v1/lead-lists" && method === "POST") {
      const list = ensureLeadList((body || {}).name);
      return jsonResponse({ list: Object.assign({}, list, { lead_count: db.leads.filter((lead) => lead.list_id === list.id).length }) }, 201);
    }

    if (path === "/v1/watchlists" && method === "GET") return jsonResponse({ data: db.watchlists.slice() });
    if (path === "/v1/watchlists" && method === "POST") {
      const payload = body || {};
      const watchlist = {
        id: Math.max(0, ...db.watchlists.map((w) => Number(w.id) || 0)) + 1,
        name: String(payload.name || "Untitled watchlist").trim(),
        keywords: String(payload.keywords || "").trim(),
        location: payload.location || "Worldwide",
        geo_id: null,
        filters: payload.filters || {},
        active: payload.active !== false,
        created_at: nowIso(),
        last_run_at: null,
      };
      db.watchlists.push(watchlist);
      return jsonResponse({ watchlist }, 201);
    }
    const watchMatch = path.match(/^\/v1\/watchlists\/([^/]+)(?:\/(run))?$/);
    if (watchMatch) {
      const id = decodeURIComponent(watchMatch[1]);
      const index = db.watchlists.findIndex((w) => String(w.id) === id);
      if (index < 0) return errorResponse(404, "not_found", "watchlist " + id + " not found");
      if (watchMatch[2] === "run" && method === "POST") {
        const watchlist = db.watchlists[index];
        if (!watchlist.active) return errorResponse(409, "conflict", "watchlist is paused");
        watchlist.last_run_at = nowIso();
        const matched = Math.min(clampInt(params.get("limit"), 10, 1, 50), watchlistMatches(watchlist).length);
        return jsonResponse({ new_jobs: 0, updated_jobs: matched, errors: [] });
      }
      if (method === "PATCH") {
        if (body && typeof body.active === "boolean") db.watchlists[index].active = body.active;
        return jsonResponse({ watchlist: db.watchlists[index] });
      }
      if (method === "DELETE") {
        db.watchlists.splice(index, 1);
        return jsonResponse({ deleted: true });
      }
    }

    if (path === "/v1/accounts" && method === "GET") return jsonResponse({ data: db.accounts.slice() });
    if (path === "/v1/connections" && method === "GET") return jsonResponse(pagedResponse(db.connections.slice(), params, 50, 100));
    if (path === "/v1/invitations" && method === "GET") return jsonResponse(pagedResponse(db.invitations.slice(), params, 50, 100));
    if (path === "/v1/invitations" && method === "POST") {
      const payload = body || {};
      const personId = payload.person_id || payload.public_id;
      const person = db.people_details[personId] || db.people.find((p) => p.public_id === personId || p.id === personId);
      if (!person) return errorResponse(404, "not_found", "person " + personId + " not found");
      const existing = db.invitations.find((inv) => (inv.person_id === personId || (inv.person && inv.person.public_id === personId)) && inv.status === "pending");
      if (existing) return errorResponse(409, "conflict", "an invitation is already pending for this person");
      const invitation = {
        id: Math.max(0, ...db.invitations.map((inv) => Number(inv.id) || 0)) + 1,
        person_id: person.public_id || person.id,
        person: clone(person),
        direction: "sent",
        status: "pending",
        message: payload.message || null,
        created_at: nowIso(),
      };
      db.invitations.unshift(invitation);
      return jsonResponse({ invitation }, 201);
    }
    if (path === "/v1/conversations" && method === "GET") {
      return jsonResponse(pagedResponse(db.conversations.slice(), params, 25, 50));
    }
    const convoMatch = path.match(/^\/v1\/conversations\/([^/]+)$/);
    if (convoMatch && method === "GET") {
      const row = db.conversations_details[decodeURIComponent(convoMatch[1])];
      if (!row) return errorResponse(404, "not_found", "conversation not found");
      const shallow = findConversation(convoMatch[1]);
      if (shallow) shallow.unread_count = 0;
      return jsonResponse(Object.assign({}, row, { unread_count: 0 }));
    }
    if (path === "/v1/messages" && method === "POST") {
      const payload = body || {};
      const key = String(payload.conversation_id == null ? "" : payload.conversation_id);
      const row = db.conversations_details[key];
      if (!row) return errorResponse(404, "not_found", "conversation not found");
      const text = String(payload.message || "").trim();
      if (!text) return errorResponse(422, "validation_error", "message is required");
      const message = {
        id: Math.max(0, ...(row.messages || []).map((m) => Number(m.id) || 0)) + 1,
        sender: "account",
        from_me: true,
        body: text,
        text,
        created_at: nowIso(),
      };
      row.messages = (row.messages || []).concat(message);
      row.last_message = text;
      row.last_message_at = message.created_at;
      row.last_sender = "account";
      row.unread_count = 0;
      const shallow = findConversation(key);
      if (shallow) {
        shallow.last_message = text;
        shallow.last_message_at = message.created_at;
        shallow.last_sender = "account";
        shallow.unread_count = 0;
      }
      db.accounts.forEach((account) => { account.unread_messages = Math.max(0, Number(account.unread_messages || 0) - 1); });
      return jsonResponse({ message, conversation: row }, 201);
    }

    if (path === "/v1/retention" && method === "GET") return jsonResponse(db.retention);
    if (path === "/v1/retention/run" && method === "POST") {
      const audit = makeAudit("retention", (body || {}).actor, null, null, { jobs: 0, job_provenance: 0, job_events: 0, webhook_deliveries: 0, exports: 0 }, { cutoffs: "All retention cutoffs are disabled in this demo" });
      db.retention.last_run = audit;
      return jsonResponse({ counts: audit.counts, audit });
    }
    if (path === "/v1/deletions" && method === "GET") return jsonResponse(db.deletions);
    if (path === "/v1/deletions" && method === "POST") {
      const payload = body || {};
      const from = payload.date_from || null;
      const to = payload.date_to || null;
      if (!from && !to) return errorResponse(422, "validation_error", "date_from or date_to is required");
      const inRange = (job) => {
        const day = String(job.first_seen_at || "").slice(0, 10);
        return (!from || day >= from) && (!to || day <= to);
      };
      const removed = db.jobs.filter(inRange);
      const removedIds = new Set(removed.map((job) => job.job_id));
      db.jobs = db.jobs.filter((job) => !removedIds.has(job.job_id));
      db.leads = db.leads.filter((lead) => !removedIds.has(Number(lead.job_id)));
      db.status.database.jobs = db.jobs.length;
      db.status.database.active_jobs = db.jobs.filter((job) => !job.closed_at).length;
      db.health.jobs = db.jobs.length;
      const audit = makeAudit(
        "delete_range",
        payload.actor,
        from,
        to,
        { jobs: removed.length, job_provenance: removed.length, job_events: 0 },
        { criteria: "jobs first_seen_at in range; dependent rows removed in this browser session", job_ids: removed.slice(0, 200).map((job) => job.job_id) }
      );
      return jsonResponse(Object.assign({ deleted: audit.counts }, audit));
    }

    if ((path === "/v1/export" || path === "/v1/export/slice") && method === "GET") return exportResponse(url, params);

    return errorResponse(404, "not_found", "This demo shim does not handle " + method + " " + path);
  }

  window.fetch = async function (input, init) {
    const raw = typeof input === "string" ? input : (input && input.url) || String(input);
    const target = new URL(raw, location.href);
    if (target.origin !== location.origin || !/^\/(health|v1\/)/.test(target.pathname)) {
      return nativeFetch(input, init);
    }
    await ready;
    const method = String((init && init.method) || (input && input.method) || "GET").toUpperCase();
    let body = null;
    if (method !== "GET" && method !== "HEAD") {
      const rawBody = init && init.body != null ? init.body : null;
      if (typeof rawBody === "string" && rawBody) {
        try { body = JSON.parse(rawBody); } catch (err) { body = rawBody; }
      } else if (rawBody instanceof FormData) {
        body = Object.fromEntries(rawBody.entries());
      }
    }
    try {
      return await route(target, method, body);
    } catch (err) {
      return errorResponse(500, "demo_shim_error", err && err.message ? err.message : "Static demo shim failed.");
    }
  };
})();
