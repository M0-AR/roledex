#!/usr/bin/env python3
"""Build the static Roledex demo that powers the GitHub Pages product tour."""

from __future__ import annotations

import argparse
import itertools
import json
import shutil
import sqlite3
import sys
import threading
import urllib.error
import urllib.parse
import urllib.request
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[1]
STATIC = ROOT / "app" / "ui" / "static"
TEMPLATE = ROOT / "app" / "ui" / "templates" / "index.html"
SHIM = ROOT / "preview" / "demo-shim.js"


class Api:
    def __init__(self, base_url: str, api_key: str | None = None) -> None:
        self.base_url = base_url.rstrip("/")
        self.api_key = api_key

    def _request(self, path: str) -> urllib.request.Request:
        headers = {"Accept": "application/json"}
        if self.api_key:
            headers["X-Api-Key"] = self.api_key
        return urllib.request.Request(self.base_url + path, headers=headers)

    def json(self, path: str) -> Any:
        with urllib.request.urlopen(self._request(path), timeout=60) as response:
            return json.load(response)

    def bytes(self, path: str) -> tuple[bytes, str]:
        with urllib.request.urlopen(self._request(path), timeout=120) as response:
            return response.read(), response.headers.get("content-disposition", "")


def paginate(api: Api, path: str, *, limit: int, offset_param: str = "offset") -> list[dict[str, Any]]:
    items: list[dict[str, Any]] = []
    page = 1
    sep = "&" if "?" in path else "?"
    while True:
        value = page if offset_param == "page" else (page - 1) * limit
        url = f"{path}{sep}limit={limit}&{offset_param}={value}"
        payload = api.json(url)
        batch = payload.get("data") or []
        items.extend(batch)
        total = payload.get("total")
        if len(batch) < limit or (total is not None and len(items) >= int(total)):
            break
        page += 1
        if page > 50:
            raise RuntimeError(f"pagination did not finish for {path}")
    return items


def parallel(values: list[Any], fn, workers: int = 12) -> list[Any]:
    with ThreadPoolExecutor(max_workers=workers) as pool:
        return list(pool.map(fn, values))


def _reset_usage(demo_db: str | None) -> None:
    if not demo_db:
        return
    try:
        with sqlite3.connect(demo_db, timeout=30) as conn:
            conn.execute("DELETE FROM account_usage WHERE action IN ('profile_views', 'people_searches')")
    except sqlite3.Error as exc:
        print(f"warning: could not reset scratch account usage: {exc}", file=sys.stderr)


def capture(api: Api, demo_db: str | None = None) -> dict[str, Any]:
    jobs_list = paginate(api, "/v1/jobs?sort=newest", limit=50, offset_param="offset")
    companies = paginate(api, "/v1/companies", limit=50, offset_param="offset")
    people = paginate(api, "/v1/people", limit=50, offset_param="page")

    job_details = parallel(
        [job["job_id"] for job in jobs_list],
        lambda job_id: api.json(f"/v1/jobs/{job_id}?include_provenance=true"),
    )

    company_keys = [str(company.get("slug") or company.get("id") or company.get("name")) for company in companies]
    company_raw = parallel(company_keys, lambda key: api.json(f"/v1/companies/{urllib.parse.quote(key)}"))
    company_employees = parallel(
        company_keys, lambda key: api.json(f"/v1/companies/{urllib.parse.quote(key)}/employees?limit=25")
    )
    company_posts = parallel(
        company_keys, lambda key: api.json(f"/v1/companies/{urllib.parse.quote(key)}/posts?limit=10")
    )

    person_ids = [str(person.get("public_id") or person.get("id")) for person in people]
    detail_counter = itertools.count()
    detail_lock = threading.Lock()

    def person_detail(pid: str) -> Any:
        if demo_db:
            with detail_lock:
                index = next(detail_counter)
                if index % 25 == 0:
                    _reset_usage(demo_db)
        return api.json(f"/v1/people/{urllib.parse.quote(pid)}")

    _reset_usage(demo_db)
    person_details = parallel(person_ids, person_detail)
    _reset_usage(demo_db)
    person_posts = parallel(
        person_ids, lambda pid: api.json(f"/v1/people/{urllib.parse.quote(pid)}/posts?limit=10")
    )

    conversations = api.json("/v1/conversations?limit=100")
    conversations_details = {
        str(row["id"]): api.json(f"/v1/conversations/{row['id']}")
        for row in conversations.get("data") or []
    }

    snapshot: dict[str, Any] = {
        "meta": {
            "name": "Roledex static demo",
            "version": "0.2.0",
            "captured_at": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
            "note": "Local demo snapshot. Mutations stay in this browser tab and reset on reload.",
        },
        "health": api.json("/health"),
        "stats": api.json("/v1/stats"),
        "quality": api.json("/v1/quality?history_limit=30"),
        "status": api.json("/v1/status"),
        "dataset": api.json("/v1/dataset"),
        "dataset_days": api.json("/v1/dataset/days"),
        "watchlists": api.json("/v1/watchlists"),
        "lead_lists": api.json("/v1/lead-lists"),
        "leads": api.json("/v1/leads?limit=200"),
        "accounts": api.json("/v1/accounts"),
        "connections": api.json("/v1/connections?limit=100"),
        "invitations": api.json("/v1/invitations?limit=100"),
        "conversations": conversations,
        "conversations_details": conversations_details,
        "people": people,
        "people_details": dict(zip(person_ids, person_details)),
        "people_posts": {pid: payload.get("data") or [] for pid, payload in zip(person_ids, person_posts)},
        "companies": companies,
        "company_details": {
            key: payload.get("company") or {}
            for key, payload in zip(company_keys, company_raw)
        },
        "company_employees": {
            key: (payload.get("data") or [])
            for key, payload in zip(company_keys, company_employees)
        },
        "company_posts": {
            key: (payload.get("data") or [])
            for key, payload in zip(company_keys, company_posts)
        },
        "jobs": [detail for detail in job_details if isinstance(detail, dict)],
        "retention": api.json("/v1/retention"),
        "deletions": api.json("/v1/deletions?limit=100&offset=0"),
    }
    return snapshot


def build_assets(out_dir: Path, demo_dir: Path, api: Api, snapshot: dict[str, Any]) -> None:
    assets = demo_dir / "assets"
    assets.mkdir(parents=True, exist_ok=True)
    downloads = demo_dir / "downloads"
    downloads.mkdir(parents=True, exist_ok=True)

    html = TEMPLATE.read_text(encoding="utf-8")
    html = html.replace("/static/fonts/", "./assets/fonts/")
    html = html.replace("/static/app.css", "./assets/app.css")
    html = html.replace(
        '<script src="/static/app.js"></script>',
        '<script src="./assets/api-shim.js"></script>\n  <script src="./assets/app.js"></script>',
    )
    (demo_dir / "index.html").write_text(html, encoding="utf-8")

    css = (STATIC / "app.css").read_text(encoding="utf-8").replace("/static/fonts/", "./fonts/")
    (assets / "app.css").write_text(css, encoding="utf-8")

    js = (STATIC / "app.js").read_text(encoding="utf-8").replace(
        '"/static/market-scene.mjs"', 'new URL("./assets/market-scene.mjs", document.baseURI).href'
    )
    (assets / "app.js").write_text(js, encoding="utf-8")

    shutil.copy2(STATIC / "market-scene.mjs", assets / "market-scene.mjs")
    shutil.copytree(STATIC / "vendor", assets / "vendor", dirs_exist_ok=True)
    shutil.copytree(STATIC / "fonts", assets / "fonts", dirs_exist_ok=True)
    shutil.copy2(SHIM, assets / "api-shim.js")

    (assets / "snapshot.json").write_text(
        json.dumps(snapshot, ensure_ascii=False, separators=(",", ":")), encoding="utf-8"
    )

    days = snapshot.get("dataset_days", {}).get("data") or []
    download_meta: dict[str, Any] = {}
    if days:
        day = str(days[-1]["day"])
        for key, suffix, query in (
            ("base", "", f"/v1/export?format=parquet&day={day}"),
            ("provenance", "-provenance", f"/v1/export?format=parquet&day={day}&include_provenance=true"),
        ):
            try:
                body, disposition = api.bytes(query)
            except urllib.error.HTTPError as exc:
                print(f"warning: could not download {query}: {exc}", file=sys.stderr)
                continue
            name = f"roledex-{day}{suffix}.parquet"
            (downloads / name).write_bytes(body)
            download_meta.setdefault(day, {})[key] = {
                "file": name,
                "bytes": len(body),
                "disposition": disposition,
            }
    (assets / "downloads.json").write_text(json.dumps(download_meta, indent=2), encoding="utf-8")

    if out_dir != demo_dir:
        shutil.copytree(demo_dir, out_dir, dirs_exist_ok=True)


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--base-url", default="http://127.0.0.1:8010", help="running local Roledex API")
    parser.add_argument("--api-key", default=None, help="optional X-Api-Key value")
    parser.add_argument("--out", default=str(ROOT / "demo"), help="output directory for the static demo")
    parser.add_argument("--demo-db", default=None, help="optional scratch SQLite path whose account usage is reset during capture")
    args = parser.parse_args()

    api = Api(args.base_url, args.api_key)
    try:
        snapshot = capture(api, args.demo_db)
    except urllib.error.URLError as exc:
        print(f"error: cannot reach Roledex at {args.base_url}: {exc}", file=sys.stderr)
        print("start the server first, or pass --base-url", file=sys.stderr)
        return 2

    demo_dir = ROOT / "demo"
    if demo_dir.exists():
        shutil.rmtree(demo_dir)
    build_assets(Path(args.out), demo_dir, api, snapshot)

    size = sum(path.stat().st_size for path in Path(args.out).rglob("*") if path.is_file())
    print(
        json.dumps(
            {
                "out": str(Path(args.out).resolve()),
                "jobs": len(snapshot["jobs"]),
                "companies": len(snapshot["companies"]),
                "people": len(snapshot["people"]),
                "leads": snapshot["leads"].get("total"),
                "dataset_days": len(snapshot["dataset_days"].get("data") or []),
                "bytes": size,
            },
            indent=2,
        )
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
