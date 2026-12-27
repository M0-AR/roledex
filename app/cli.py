import argparse
import json
from datetime import datetime, timezone

from app.config import settings


def _print(data) -> None:
    print(json.dumps(data, indent=2, ensure_ascii=False, default=str))


def cmd_init_db(args) -> int:
    from app.db import init_db

    init_db()
    print(settings.db)
    return 0


def cmd_serve(args) -> int:
    import uvicorn

    uvicorn.run(
        "app.main:app",
        host=args.host or settings.host,
        port=args.port or settings.port,
        reload=args.reload,
    )
    return 0


def cmd_collect(args) -> int:
    from app.service.watchlists import list_watchlists, run_watchlist_by_id

    if args.watchlist is not None:
        targets = [run_watchlist_by_id(args.watchlist, limit_override=args.limit)]
    else:
        targets = []
        for watchlist in list_watchlists():
            if not watchlist.get("active"):
                continue
            try:
                targets.append(run_watchlist_by_id(watchlist["id"], limit_override=args.limit))
            except Exception as exc:
                targets.append({"watchlist_id": watchlist["id"], "status": "error", "errors": [str(exc)]})
    for summary in targets:
        _print(summary)
    return 0 if all(item.get("status") != "error" for item in targets) else 1


def cmd_fetch_job(args) -> int:
    from app.collector.http import GuestClient
    from app.collector.runner import recover_job

    client = GuestClient()
    results = []
    try:
        for job_id in args.job_ids:
            try:
                results.append(recover_job(job_id, client=client))
            except Exception as exc:
                results.append({"job_id": job_id, "status": "error", "errors": [str(exc)]})
        if results:
            results[-1]["http_stats"] = dict(client.stats)
    finally:
        client.close()
    _print(results)
    return 0 if all(item.get("status") != "error" for item in results) else 1


def cmd_probe(args) -> int:
    from app.collector.http import GuestClient
    from app.collector.search import probe_page_size

    client = GuestClient()
    try:
        size = probe_page_size(client, args.keywords, args.location, args.geo_id)
        _print({"page_size": size, "http_stats": client.stats})
    finally:
        client.close()
    return 0


def cmd_export(args) -> int:
    from app.service.export import build_daily_export

    day = args.day or datetime.now(timezone.utc).strftime("%Y-%m-%d")
    _print(
        build_daily_export(
            day, include_provenance=bool(getattr(args, "include_provenance", False))
        )
    )
    return 0


def cmd_retention(args) -> int:
    from app.service.retention import apply_retention

    _print(apply_retention(actor=args.actor))
    return 0


def cmd_delete(args) -> int:
    from app.service.errors import ServiceError
    from app.service.retention import delete_range

    try:
        record = delete_range(
            args.date_from, args.date_to, actor=args.actor
        )
    except ServiceError as exc:
        _print({"error": {"code": exc.code, "message": exc.message}})
        return 2
    _print(record)
    return 0


def cmd_stats(args) -> int:
    from app.service.stats import get_stats

    _print(get_stats())
    return 0


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="roledex", description="Local job-market index")
    sub = parser.add_subparsers(dest="command")

    p = sub.add_parser("init-db", help="create the SQLite database and schema")
    p.set_defaults(func=cmd_init_db)

    p = sub.add_parser("serve", help="run the API, MCP server, and UI")
    p.add_argument("--host", default=None)
    p.add_argument("--port", type=int, default=None)
    p.add_argument("--reload", action="store_true")
    p.set_defaults(func=cmd_serve)

    p = sub.add_parser("collect", help="run collection now")
    p.add_argument("--watchlist", type=int, default=None, help="watchlist id (default: all active)")
    p.add_argument("--limit", type=int, default=None, help="max cards per watchlist")
    p.set_defaults(func=cmd_collect)

    p = sub.add_parser("fetch-job", help="fetch one or more jobs directly by LinkedIn job id")
    p.add_argument("job_ids", nargs="+", type=int, metavar="JOB_ID")
    p.set_defaults(func=cmd_fetch_job)

    p = sub.add_parser("probe", help="probe the live LinkedIn search page size")
    p.add_argument("--keywords", default="software engineer")
    p.add_argument("--location", default="United States")
    p.add_argument("--geo-id", default=None)
    p.set_defaults(func=cmd_probe)

    p = sub.add_parser("export-day", help="build a dated Parquet snapshot")
    p.add_argument("--day", default=None, help="YYYY-MM-DD (default: today UTC)")
    p.add_argument(
        "--include-provenance",
        action="store_true",
        help="append provenance columns after the canonical 30",
    )
    p.set_defaults(func=cmd_export)

    p = sub.add_parser(
        "retention",
        aliases=["retention-run"],
        help="apply configured retention policy now",
    )
    p.add_argument("--actor", default="cli")
    p.set_defaults(func=cmd_retention)

    p = sub.add_parser(
        "delete",
        aliases=["delete-range", "purge"],
        help="delete jobs and exports in an inclusive date range",
    )
    p.add_argument("--from", "--date-from", dest="date_from", default=None, help="YYYY-MM-DD")
    p.add_argument("--to", "--date-to", dest="date_to", default=None, help="YYYY-MM-DD")
    p.add_argument("--actor", default="cli")
    p.set_defaults(func=cmd_delete)

    p = sub.add_parser("stats", help="print index statistics as JSON")
    p.set_defaults(func=cmd_stats)

    return parser


def main(argv=None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)
    if not getattr(args, "func", None):
        parser.print_help()
        return 2
    return args.func(args)


if __name__ == "__main__":
    raise SystemExit(main())
