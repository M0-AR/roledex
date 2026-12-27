import hashlib
import json
from datetime import datetime, timedelta, timezone
from typing import Any

from app.collector.normalize import parse_location
from app.config import settings
from app.db import db, now_iso
from app.service.errors import NotFoundError, ServiceError

LIMITS: dict[str, dict[str, int]] = {
    "profile_views": {"daily": 125, "weekly": 600},
    "people_searches": {"daily": 150, "weekly": 750},
    "connection_requests": {"daily": 20, "weekly": 100},
    "messages": {"daily": 40, "weekly": 200},
    "posts_published": {"daily": 1, "weekly": 7},
}

REACTION_TYPES = {"like", "celebrate", "support", "love", "insightful", "funny"}

SYNTHETIC_COMPANIES = [
    (900000001, "Aurora Systems", "aurora-systems", "Software Development", 201, 500, "Austin", "US", "aurora-systems.example"),
    (900000002, "Blue Harbor Health", "blue-harbor-health", "Hospitals and Health Care", 501, 1000, "Boston", "US", "blueharbor.example"),
    (900000003, "Cedar & Finch", "cedar-and-finch", "Design Services", 11, 50, "London", "GB", "cedarfinch.example"),
    (900000004, "Driftwood Logistics", "driftwood-logistics", "Transportation and Logistics", 1001, 5000, "Rotterdam", "NL", "driftwood.example"),
    (900000005, "Ember Analytics", "ember-analytics", "Data Infrastructure and Analytics", 51, 200, "Berlin", "DE", "ember-analytics.example"),
    (900000006, "Fable Commerce", "fable-commerce", "Retail", 201, 500, "Toronto", "CA", "fable-commerce.example"),
]

FIRST_NAMES = [
    "Ava", "Liam", "Maya", "Noah", "Sofia", "Ethan", "Lina", "Omar", "Grace", "Mateo",
    "Nora", "Hassan", "Ivy", "Leo", "Zara", "Elias", "Chloe", "Rami", "Amara", "Theo",
    "Layla", "Jonas", "Mina", "Caleb", "Priya", "Felix", "Elena", "Samir", "Hannah", "Diego",
]
LAST_NAMES = [
    "Khan", "Miller", "Torres", "Patel", "Nguyen", "Silva", "Haddad", "Brooks", "Lin", "Bauer",
    "Carter", "Rahman", "Diaz", "Novak", "Okafor", "Reed", "Sato", "Varga", "Wells", "Yilmaz",
]
ROLE_TEMPLATES = [
    "Senior {role}", "{role}", "Lead {role}", "Principal {role}",
]
ROLE_BY_INDEX = [
    "Software Engineer", "Account Executive", "Product Manager",
    "Data Scientist", "Marketing Manager", "Operations Lead",
    "Customer Success Manager", "Recruiter", "Financial Analyst",
]
SKILL_POOL = [
    "Python", "SQL", "Salesforce", "Product Strategy", "Stakeholder Management",
    "Data Modeling", "B2B Sales", "Figma", "Project Management", "Kubernetes",
    "Budgeting", "Recruiting", "Account Management", "Analytics", "Leadership",
]
SCHOOLS = [
    "State University", "Northfield College", "University of Toronto",
    "Technical University of Berlin", "King's College London", "Boston College",
]


def _hash_int(text: str, mod: int) -> int:
    return int(hashlib.sha1(text.encode("utf-8")).hexdigest()[:12], 16) % mod


def _now() -> datetime:
    return datetime.now(timezone.utc)


def _iso(dt: datetime) -> str:
    return dt.astimezone(timezone.utc).replace(microsecond=0).isoformat().replace("+00:00", "Z")


def _parse_iso(value: str | None) -> datetime | None:
    if not value:
        return None
    try:
        return datetime.fromisoformat(str(value).replace("Z", "+00:00"))
    except ValueError:
        return None


def _person_name(company_id: int, index: int) -> str:
    seed = abs(int(company_id)) * 7 + index * 13
    first = FIRST_NAMES[seed % len(FIRST_NAMES)]
    last = LAST_NAMES[(seed // 5 + index) % len(LAST_NAMES)]
    return f"{first} {last}"


def _company_row_from_source(row: Any) -> dict[str, Any]:
    d = dict(row)
    hq = d.get("hq") or ""
    loc = parse_location(hq) if hq else {}
    hq_city = d.get("city") or loc.get("city") or (str(hq).split(",")[0].strip() if hq else None)
    hq_country = d.get("country_code") or loc.get("country_code")
    if not hq_country and len(str(hq).strip()) == 2 and str(hq).strip().isalpha():
        hq_country = str(hq).strip().upper()
    cid = d.get("company_id")
    if cid is None:
        cid = -int(d.get("id") or 0)
    slug = d.get("slug")
    return {
        "company_id": int(cid),
        "name": d.get("name"),
        "slug": slug,
        "linkedin_url": d.get("linkedin_url") or (f"https://www.linkedin.com/company/{slug}" if slug else None),
        "logo_url": d.get("logo_url"),
        "industry": d.get("industry"),
        "size_min": d.get("size_min"),
        "size_max": d.get("size_max"),
        "member_count": d.get("member_count") or ((_hash_int(f"members:{slug}", 4000) + 120) if slug else None),
        "hq_city": hq_city,
        "hq_country": hq_country,
        "website": d.get("website"),
        "description": d.get("description"),
        "followers": d.get("followers") or ((_hash_int(f"followers:{slug}", 50000) + 950) if slug else None),
    }


def _sync_directory(conn: Any) -> None:
    now = now_iso()
    rows = conn.execute("SELECT * FROM companies ORDER BY id").fetchall()
    for row in rows:
        source = _company_row_from_source(row)
        exists = conn.execute(
            "SELECT company_id FROM linkedin_companies WHERE company_id = ?", (source["company_id"],)
        ).fetchone()
        if not exists:
            conn.execute(
                "INSERT OR IGNORE INTO linkedin_companies "
                "(company_id, name, slug, linkedin_url, logo_url, industry, size_min, size_max, member_count, "
                "hq_city, hq_country, website, description, followers, updated_at) "
                "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
                (
                    source["company_id"], source["name"], source["slug"], source["linkedin_url"],
                    source["logo_url"], source["industry"], source["size_min"], source["size_max"],
                    source["member_count"], source["hq_city"], source["hq_country"], source["website"],
                    source["description"], source["followers"], now,
                ),
            )
    for cid, name, slug, industry, smin, smax, city, country, website in SYNTHETIC_COMPANIES:
        conn.execute(
            "INSERT OR IGNORE INTO linkedin_companies "
            "(company_id, name, slug, linkedin_url, logo_url, industry, size_min, size_max, member_count, "
            "hq_city, hq_country, website, description, followers, updated_at) "
            "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
            (
                cid, name, slug, f"https://www.linkedin.com/company/{slug}",
                f"https://media.example.com/logos/{slug}.png", industry, smin, smax,
                _hash_int(f"members:{slug}", 4000) + 200, city, country, website,
                f"{name} is a simulated company profile in the local LinkedIn directory.",
                _hash_int(f"followers:{slug}", 90000) + 800, now,
            ),
        )

    companies = conn.execute("SELECT * FROM linkedin_companies ORDER BY company_id").fetchall()
    for c_row in companies:
        cid = int(c_row["company_id"])
        id_part = str(cid).replace("-", "n")
        base = abs(cid)
        for idx in range(3):
            person_id = f"sim-{id_part}-{idx + 1}"
            existing = conn.execute(
                "SELECT person_id FROM linkedin_people WHERE person_id = ?", (person_id,)
            ).fetchone()
            if not existing:
                seed = base * 11 + idx * 17
                role = ROLE_BY_INDEX[seed % len(ROLE_BY_INDEX)]
                prefix = ["Senior", "Lead", ""][seed % 3]
                headline = f"{prefix + ' ' if prefix else ''}{role} at {c_row['name']}"
                location_parts = [p for p in (c_row["hq_city"], c_row["hq_country"]) if p]
                conn.execute(
                    "INSERT OR IGNORE INTO linkedin_people "
                    "(person_id, name, headline, location, profile_url, company_id, company_name, about, "
                    "connection_degree, created_at) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
                    (
                        person_id, _person_name(base, idx), headline, ", ".join(location_parts) or None,
                        f"https://www.linkedin.com/in/{person_id}", cid, c_row["name"],
                        f"Simulated profile for {_person_name(base, idx)}, {role.lower()} at {c_row['name']}.",
                        2 + (seed % 2), now,
                    ),
                )
            conn.execute(
                "INSERT OR IGNORE INTO linkedin_company_employees (company_id, person_id) VALUES (?, ?)",
                (cid, person_id),
            )

    people = conn.execute("SELECT * FROM linkedin_people ORDER BY person_id").fetchall()
    for c_row in companies:
        cid = int(c_row["company_id"])
        for pidx in range(2):
            key = f"company-post:{cid}:{pidx}"
            post_id = str(int(hashlib.sha1(key.encode("utf-8")).hexdigest()[:16], 16))
            exists = conn.execute("SELECT post_id FROM linkedin_posts WHERE post_id = ?", (post_id,)).fetchone()
            if exists:
                continue
            hours_ago = 2 if pidx == 0 else 55 + (_hash_int(key, 400))
            posted_at = _iso(_now() - timedelta(hours=hours_ago))
            topic = ["hiring", "culture", "product", "growth"][_hash_int(key + "t", 4)]
            text = (
                f"{c_row['name']} update ({topic}): our {c_row['industry'] or 'team'} group is sharing "
                f"what we are building this quarter. Simulated post for local account workflows."
            )
            conn.execute(
                "INSERT INTO linkedin_posts "
                "(post_id, company_id, author_name, author_person_id, author_headline, author_url, text, posted_at, "
                "url, likes, comments, created_at) VALUES (?, ?, ?, NULL, ?, ?, ?, ?, ?, ?, ?, ?)",
                (
                    post_id, cid, c_row["name"], c_row["industry"], c_row["linkedin_url"], text, posted_at,
                    f"https://www.linkedin.com/posts/sim-{post_id}", _hash_int(key + "l", 240) + 5,
                    _hash_int(key + "c", 40) + 1, now,
                ),
            )
    for p_row in people:
        pid = p_row["person_id"]
        key = f"person-post:{pid}"
        post_id = str(int(hashlib.sha1(key.encode("utf-8")).hexdigest()[:16], 16))
        exists = conn.execute("SELECT post_id FROM linkedin_posts WHERE post_id = ?", (post_id,)).fetchone()
        if exists:
            continue
        hours_ago = 6 + (_hash_int(key, 180))
        posted_at = _iso(_now() - timedelta(hours=hours_ago))
        text = (
            f"{p_row['name']}: reflecting on {p_row['headline'] or 'work'} and the teams building "
            "thoughtful products. Simulated LinkedIn post."
        )
        conn.execute(
            "INSERT INTO linkedin_posts "
            "(post_id, company_id, author_name, author_person_id, author_headline, author_url, text, posted_at, "
            "url, likes, comments, created_at) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
            (
                post_id, p_row["company_id"], p_row["name"], pid, p_row["headline"], p_row["profile_url"],
                text, posted_at, f"https://www.linkedin.com/posts/sim-{post_id}",
                _hash_int(key + "l", 150) + 2, _hash_int(key + "c", 20), now,
            ),
        )


def account_id_for_key(key: str) -> str:
    if key == settings.api_key:
        return "acc_local"
    return "acc_" + hashlib.sha1(key.encode("utf-8")).hexdigest()[:12]


def _seed_account(conn: Any, account_id: str) -> None:
    _sync_directory(conn)
    connections = conn.execute(
        "SELECT COUNT(*) FROM account_connections WHERE account_id = ?", (account_id,)
    ).fetchone()[0]
    people = conn.execute("SELECT * FROM linkedin_people ORDER BY person_id LIMIT 20").fetchall()
    if not people:
        return
    now = _now()
    if connections == 0:
        for idx, person in enumerate(people[:3]):
            conn.execute(
                "INSERT OR IGNORE INTO account_connections (account_id, person_id, connected_at) VALUES (?, ?, ?)",
                (account_id, person["person_id"], _iso(now - timedelta(days=idx + 1))),
            )
    existing_invites = conn.execute(
        "SELECT COUNT(*) FROM account_invitations WHERE account_id = ?", (account_id,)
    ).fetchone()[0]
    if existing_invites == 0 and len(people) > 3:
        conn.execute(
            "INSERT INTO account_invitations (account_id, person_id, message, direction, status, created_at) "
            "VALUES (?, ?, ?, 'received', 'pending', ?)",
            (account_id, people[3]["person_id"], "Would love to connect and compare notes.", _iso(now - timedelta(days=1))),
        )
    existing_convos = conn.execute(
        "SELECT COUNT(*) FROM account_conversations WHERE account_id = ?", (account_id,)
    ).fetchone()[0]
    if existing_convos == 0:
        person = people[0]
        created = _iso(now - timedelta(days=2))
        last = _iso(now - timedelta(hours=3))
        cur = conn.execute(
            "INSERT INTO account_conversations (account_id, person_id, created_at, last_message_at) VALUES (?, ?, ?, ?)",
            (account_id, person["person_id"], created, last),
        )
        convo_id = cur.lastrowid
        conn.execute(
            "INSERT INTO account_messages (conversation_id, account_id, sender, body, created_at) VALUES (?, ?, 'person', ?, ?)",
            (convo_id, account_id, "Hi! Glad to connect. Are you still exploring new opportunities?", _iso(now - timedelta(days=2, hours=-1))),
        )
        conn.execute(
            "INSERT INTO account_messages (conversation_id, account_id, sender, body, created_at) VALUES (?, ?, 'account', ?, ?)",
            (convo_id, account_id, "Thanks for reaching out. Happy to stay in touch.", _iso(now - timedelta(days=1))),
        )
        conn.execute(
            "INSERT INTO account_messages (conversation_id, account_id, sender, body, created_at) VALUES (?, ?, 'person', ?, ?)",
            (convo_id, account_id, "Great, let's catch up this week.", last),
        )


def ensure_account(conn: Any, key: str) -> dict[str, Any]:
    account_id = account_id_for_key(key)
    row = conn.execute(
        "SELECT * FROM accounts WHERE account_id = ? OR (api_key = ? AND ? = 'default')",
        (account_id, key, account_id),
    ).fetchone()
    if row is None:
        name = "Local Demo Account" if key == settings.api_key else f"Simulated Account {account_id[-4:]}"
        headline = "Independent Consultant & Talent Advisor"
        conn.execute(
            "INSERT INTO accounts (account_id, api_key, name, headline, profile_url, status, simulated, created_at) "
            "VALUES (?, ?, ?, ?, ?, 'ok', 1, ?)",
            (account_id, key, name, headline, f"https://www.linkedin.com/in/{account_id}", now_iso()),
        )
        row = conn.execute("SELECT * FROM accounts WHERE account_id = ?", (account_id,)).fetchone()
        _seed_account(conn, account_id)
    return dict(row)


def _resolve_account(conn: Any, key: str, account_id: str | int | None = None) -> dict[str, Any]:
    default = ensure_account(conn, key)
    if account_id in (None, "", "default", default["account_id"], str(default["id"])):
        return default
    row = conn.execute(
        "SELECT * FROM accounts WHERE account_id = ? AND api_key = ?", (str(account_id), key)
    ).fetchone()
    if row is None and str(account_id).isdigit():
        row = conn.execute(
            "SELECT * FROM accounts WHERE id = ? AND api_key = ?", (int(account_id), key)
        ).fetchone()
    if row is None:
        raise NotFoundError("account_not_found", f"account {account_id} not found")
    return dict(row)


def _week_start(now: datetime) -> str:
    return (now - timedelta(days=now.weekday())).date().isoformat()


def _warmup_factor(created_at: str | None, now: datetime) -> tuple[float, int]:
    created = _parse_iso(created_at) or now
    age_days = max(0, (now - created).days)
    if age_days < 7:
        return 0.25, 21 - age_days
    if age_days < 14:
        return 0.5, 21 - age_days
    if age_days < 21:
        return 0.75, 21 - age_days
    return 1.0, 0


def _usage_counts(conn: Any, account_id: str, action: str, now: datetime) -> tuple[int, int]:
    today = now.date().isoformat()
    week_start = _week_start(now)
    rows = conn.execute(
        "SELECT substr(created_at, 1, 10) AS day, COUNT(*) AS n FROM account_usage "
        "WHERE account_id = ? AND action = ? AND substr(created_at, 1, 10) >= ? GROUP BY day",
        (account_id, action, week_start),
    ).fetchall()
    daily = 0
    weekly = 0
    for row in rows:
        weekly += int(row["n"])
        if row["day"] == today:
            daily = int(row["n"])
    return daily, weekly


def account_limits(conn: Any, account: dict[str, Any], now: datetime | None = None) -> dict[str, Any]:
    now = now or _now()
    factor, warmup_days = _warmup_factor(account.get("created_at"), now)
    result: dict[str, Any] = {"warmup": {"scale": factor, "days_remaining": warmup_days}}
    for action, base in LIMITS.items():
        daily_used, weekly_used = _usage_counts(conn, account["account_id"], action, now)
        daily_limit = max(1, int(base["daily"] * factor))
        weekly_limit = max(1, int(base["weekly"] * factor))
        result[action] = {
            "daily_limit": daily_limit,
            "daily_used": daily_used,
            "daily_remaining": max(0, daily_limit - daily_used),
            "weekly_limit": weekly_limit,
            "weekly_used": weekly_used,
            "weekly_remaining": max(0, weekly_limit - weekly_used),
        }
    return result


def _check_usage(conn: Any, account_id: str, action: str, now: datetime | None = None) -> None:
    now = now or _now()
    account = conn.execute("SELECT * FROM accounts WHERE account_id = ?", (account_id,)).fetchone()
    if account is None:
        raise NotFoundError("account_not_found", f"account {account_id} not found")
    if account["status"] != "ok":
        raise ServiceError("account_paused", f"account {account_id} is {account['status']}", 423)
    if settings.account_working_hours_only and (now.hour < 8 or now.hour >= 20):
        raise ServiceError("outside_working_hours", "account actions are limited to 08:00-20:00 UTC", 403)
    factor, _ = _warmup_factor(account["created_at"], now)
    base = LIMITS[action]
    daily_limit = max(1, int(base["daily"] * factor))
    weekly_limit = max(1, int(base["weekly"] * factor))
    daily_used, weekly_used = _usage_counts(conn, account_id, action, now)
    if daily_used >= daily_limit:
        raise ServiceError("rate_limited", f"{action} daily limit reached ({daily_limit}/day)", 429)
    if weekly_used >= weekly_limit:
        raise ServiceError("rate_limited", f"{action} weekly limit reached ({weekly_limit}/week)", 429)


def _record_usage(conn: Any, account_id: str, action: str, now: datetime | None = None) -> None:
    conn.execute(
        "INSERT INTO account_usage (account_id, action, created_at) VALUES (?, ?, ?)",
        (account_id, action, _iso(now or _now())),
    )
    conn.execute("UPDATE accounts SET last_used_at = ? WHERE account_id = ?", (now_iso(), account_id))


def _touch(conn: Any, account_id: str) -> None:
    conn.execute("UPDATE accounts SET last_used_at = ? WHERE account_id = ?", (now_iso(), account_id))


def _person_dict(row: Any, full: bool = False) -> dict[str, Any]:
    d = dict(row)
    item = {
        "id": d["person_id"],
        "public_id": d["person_id"],
        "person_id": d["person_id"],
        "name": d.get("name"),
        "headline": d.get("headline"),
        "location": d.get("location"),
        "profile_url": d.get("profile_url"),
        "company_id": d.get("company_id"),
        "company_name": d.get("company_name"),
        "connection_degree": d.get("connection_degree"),
    }
    if full:
        pid = d["person_id"]
        seed = _hash_int(pid, 1000)
        skills = []
        for i in range(6):
            skill = SKILL_POOL[(seed + i * 3) % len(SKILL_POOL)]
            if skill not in skills:
                skills.append(skill)
        start_year = 2018 + (seed % 5)
        item["about"] = d.get("about")
        item["skills"] = skills
        item["experience"] = [
            {
                "title": d.get("headline") or "Professional",
                "company": d.get("company_name"),
                "company_id": d.get("company_id"),
                "location": d.get("location"),
                "start_year": start_year,
                "end_year": None,
                "current": True,
            },
            {
                "title": "Associate",
                "company": "Previous Employer",
                "location": d.get("location"),
                "start_year": start_year - 3,
                "end_year": start_year,
                "current": False,
            },
        ]
        item["education"] = [
            {
                "school": SCHOOLS[seed % len(SCHOOLS)],
                "degree": ["B.S.", "B.A.", "M.B.A."][seed % 3],
                "field": ["Computer Science", "Business", "Economics", "Design"][seed % 4],
                "start_year": start_year - 4,
                "end_year": start_year,
            }
        ]
    return item


def _company_dict(row: Any) -> dict[str, Any]:
    d = dict(row)
    return {
        "id": d["company_id"],
        "company_id": d["company_id"],
        "name": d.get("name"),
        "slug": d.get("slug"),
        "linkedin_url": d.get("linkedin_url"),
        "logo_url": d.get("logo_url"),
        "industry": d.get("industry"),
        "size": {"min": d.get("size_min"), "max": d.get("size_max")},
        "linkedin_members": d.get("member_count"),
        "headquarters": {"city": d.get("hq_city"), "country_code": d.get("hq_country")},
        "website": d.get("website"),
        "description": d.get("description"),
        "followers": d.get("followers"),
    }


def _post_dict(conn: Any, row: Any) -> dict[str, Any]:
    d = dict(row)
    company_name = None
    if d.get("company_id") is not None:
        company = conn.execute(
            "SELECT name FROM linkedin_companies WHERE company_id = ?", (d["company_id"],)
        ).fetchone()
        if company:
            company_name = company["name"]
    return {
        "id": d["post_id"],
        "post_id": d["post_id"],
        "text": d.get("text"),
        "author_name": d.get("author_name"),
        "author_person_id": d.get("author_person_id"),
        "author_headline": d.get("author_headline"),
        "author_url": d.get("author_url"),
        "company_id": d.get("company_id"),
        "company_name": company_name,
        "posted_at": d.get("posted_at"),
        "url": d.get("url"),
        "likes": d.get("likes") or 0,
        "comments": d.get("comments") or 0,
    }


def _get_account_row(conn: Any, key: str, account_id: str | int | None = None) -> dict[str, Any]:
    return _resolve_account(conn, key, account_id)


def list_accounts(key: str) -> list[dict[str, Any]]:
    with db() as conn:
        default = ensure_account(conn, key)
        rows = conn.execute("SELECT * FROM accounts WHERE api_key = ? ORDER BY id", (key,)).fetchall()
        if not rows:
            rows = [default]
        result = []
        now = _now()
        for row in rows:
            item = dict(row)
            aid = item["account_id"]
            limits = account_limits(conn, item, now)
            connections = conn.execute(
                "SELECT COUNT(*) FROM account_connections WHERE account_id = ?", (aid,)
            ).fetchone()[0]
            unread = 0
            for convo in conn.execute(
                "SELECT id FROM account_conversations WHERE account_id = ?", (aid,)
            ).fetchall():
                unread += _unread_count(conn, convo["id"])
            result.append({
                "id": aid,
                "account_id": aid,
                "name": item.get("name"),
                "headline": item.get("headline"),
                "profile_url": item.get("profile_url"),
                "status": item.get("status"),
                "simulated": bool(item.get("simulated", 1)),
                "created_at": item.get("created_at"),
                "last_used_at": item.get("last_used_at"),
                "connections_count": connections,
                "unread_messages": unread,
                "limits": limits,
            })
    return result


def get_my_profile(key: str, account_id: str | int | None = None) -> dict[str, Any]:
    with db() as conn:
        account = _resolve_account(conn, key, account_id)
        _touch(conn, account["account_id"])
        item = {
            "id": account["account_id"],
            "public_id": account["account_id"],
            "account_id": account["account_id"],
            "name": account.get("name"),
            "headline": account.get("headline"),
            "profile_url": account.get("profile_url"),
            "simulated": bool(account.get("simulated", 1)),
            "status": account.get("status"),
            "created_at": account.get("created_at"),
            "location": "Remote",
            "about": "Locally simulated LinkedIn account. No external LinkedIn session is used.",
            "experience": [
                {
                    "title": account.get("headline") or "Independent Consultant",
                    "company": "Independent",
                    "current": True,
                    "start_year": 2021,
                }
            ],
            "education": [],
            "skills": ["Research", "Outreach", "Recruiting", "Data Analysis"],
        }
    return item


def search_people(
    key: str,
    q: str | None = None,
    page: int = 1,
    limit: int = 10,
    account_id: str | int | None = None,
) -> dict[str, Any]:
    page = max(1, int(page or 1))
    limit = max(1, min(int(limit or 10), 50))
    offset = (page - 1) * limit
    with db() as conn:
        account = _get_account_row(conn, key, account_id)
        _check_usage(conn, account["account_id"], "people_searches")
        _sync_directory(conn)
        rows = conn.execute("SELECT * FROM linkedin_people ORDER BY person_id").fetchall()
        needle = (q or "").strip().lower()
        if needle:
            rows = [
                r for r in rows
                if needle in (r["name"] or "").lower()
                or needle in (r["headline"] or "").lower()
                or needle in (r["company_name"] or "").lower()
                or needle in (r["location"] or "").lower()
            ]
        total = len(rows)
        page_rows = rows[offset:offset + limit]
        _record_usage(conn, account["account_id"], "people_searches")
    return {
        "total": total,
        "page": page,
        "limit": limit,
        "data": [_person_dict(r) for r in page_rows],
    }


def get_person(key: str, public_id: str, account_id: str | int | None = None) -> dict[str, Any]:
    with db() as conn:
        account = _get_account_row(conn, key, account_id)
        _sync_directory(conn)
        row = conn.execute("SELECT * FROM linkedin_people WHERE person_id = ?", (str(public_id),)).fetchone()
        if row is None:
            raise NotFoundError("person_not_found", f"person {public_id} not found")
        _check_usage(conn, account["account_id"], "profile_views")
        _record_usage(conn, account["account_id"], "profile_views")
        return _person_dict(row, full=True)


def get_person_posts(
    key: str,
    public_id: str,
    page: int = 1,
    limit: int = 10,
    account_id: str | int | None = None,
) -> dict[str, Any]:
    page = max(1, int(page or 1))
    limit = max(1, min(int(limit or 10), 50))
    offset = (page - 1) * limit
    with db() as conn:
        account = _get_account_row(conn, key, account_id)
        _sync_directory(conn)
        person = conn.execute("SELECT * FROM linkedin_people WHERE person_id = ?", (str(public_id),)).fetchone()
        if person is None:
            raise NotFoundError("person_not_found", f"person {public_id} not found")
        rows = conn.execute(
            "SELECT * FROM linkedin_posts WHERE author_person_id = ? ORDER BY posted_at DESC, post_id DESC",
            (str(public_id),),
        ).fetchall()
        _touch(conn, account["account_id"])
        data = [_post_dict(conn, row) for row in rows[offset:offset + limit]]
    return {"total": len(rows), "page": page, "limit": limit, "data": data}


def search_linkedin_companies(
    key: str,
    q: str | None = None,
    page: int = 1,
    limit: int = 10,
    account_id: str | int | None = None,
) -> dict[str, Any]:
    page = max(1, int(page or 1))
    limit = max(1, min(int(limit or 10), 50))
    offset = (page - 1) * limit
    with db() as conn:
        ensure_account(conn, key)
        account = _resolve_account(conn, key, account_id)
        _sync_directory(conn)
        rows = conn.execute("SELECT * FROM linkedin_companies ORDER BY company_id").fetchall()
        needle = (q or "").strip().lower()
        if needle:
            rows = [
                r for r in rows
                if needle in (r["name"] or "").lower()
                or needle in (r["slug"] or "").lower()
                or needle in (r["industry"] or "").lower()
            ]
        _touch(conn, account["account_id"])
        data = [_company_dict(r) for r in rows[offset:offset + limit]]
    return {"total": len(rows), "page": page, "limit": limit, "data": data}


def _resolve_company_id(conn: Any, identifier: str | int) -> int | None:
    text = str(identifier).strip()
    _sync_directory(conn)
    if text.isdigit():
        cid = int(text)
        row = conn.execute("SELECT company_id FROM linkedin_companies WHERE company_id = ?", (cid,)).fetchone()
        if row:
            return cid
        row = conn.execute("SELECT company_id FROM companies WHERE company_id = ?", (cid,)).fetchone()
        if row:
            return int(row["company_id"])
        return None
    row = conn.execute(
        "SELECT company_id FROM linkedin_companies WHERE slug = ? OR lower(name) = lower(?)", (text, text)
    ).fetchone()
    if row:
        return int(row["company_id"])
    row = conn.execute(
        "SELECT company_id, id FROM companies WHERE slug = ? OR lower(name) = lower(?)", (text, text)
    ).fetchone()
    if row:
        return int(row["company_id"]) if row["company_id"] is not None else -int(row["id"])
    return None


def get_company_employees(
    key: str,
    company_id: str | int,
    page: int = 1,
    limit: int = 25,
    account_id: str | int | None = None,
) -> dict[str, Any]:
    page = max(1, int(page or 1))
    limit = max(1, min(int(limit or 25), 100))
    offset = (page - 1) * limit
    with db() as conn:
        account = _resolve_account(conn, key, account_id)
        cid = _resolve_company_id(conn, company_id)
        if cid is None:
            raise NotFoundError("company_not_found", f"company {company_id} not found")
        _touch(conn, account["account_id"])
        rows = conn.execute(
            "SELECT p.* FROM linkedin_company_employees e JOIN linkedin_people p ON p.person_id = e.person_id "
            "WHERE e.company_id = ? ORDER BY p.person_id",
            (cid,),
        ).fetchall()
        data = [_person_dict(r) for r in rows[offset:offset + limit]]
    return {"total": len(rows), "page": page, "limit": limit, "company_id": cid, "data": data}


def get_company_posts(
    key: str,
    company_id: str | int,
    page: int = 1,
    limit: int = 10,
    account_id: str | int | None = None,
) -> dict[str, Any]:
    page = max(1, int(page or 1))
    limit = max(1, min(int(limit or 10), 50))
    offset = (page - 1) * limit
    with db() as conn:
        account = _resolve_account(conn, key, account_id)
        cid = _resolve_company_id(conn, company_id)
        if cid is None:
            raise NotFoundError("company_not_found", f"company {company_id} not found")
        rows = conn.execute(
            "SELECT * FROM linkedin_posts WHERE company_id = ? AND author_person_id IS NULL "
            "ORDER BY posted_at DESC, post_id DESC",
            (cid,),
        ).fetchall()
        _touch(conn, account["account_id"])
        data = [_post_dict(conn, r) for r in rows[offset:offset + limit]]
    return {"total": len(rows), "page": page, "limit": limit, "company_id": cid, "data": data}


def follow_company(
    key: str,
    company_id: str | int,
    account_id: str | int | None = None,
) -> dict[str, Any]:
    with db() as conn:
        account = _resolve_account(conn, key, account_id)
        cid = _resolve_company_id(conn, company_id)
        if cid is None:
            raise NotFoundError("company_not_found", f"company {company_id} not found")
        conn.execute(
            "INSERT OR IGNORE INTO company_follows (account_id, company_id, followed_at) VALUES (?, ?, ?)",
            (account["account_id"], cid, now_iso()),
        )
        _touch(conn, account["account_id"])
        return {"followed": True, "company_id": cid, "account_id": account["account_id"]}


def list_connections(
    key: str,
    page: int = 1,
    limit: int = 25,
    account_id: str | int | None = None,
) -> dict[str, Any]:
    page = max(1, int(page or 1))
    limit = max(1, min(int(limit or 25), 100))
    offset = (page - 1) * limit
    with db() as conn:
        account = _resolve_account(conn, key, account_id)
        rows = conn.execute(
            "SELECT c.person_id, c.connected_at, p.* FROM account_connections c "
            "JOIN linkedin_people p ON p.person_id = c.person_id WHERE c.account_id = ? "
            "ORDER BY c.connected_at DESC, c.id DESC",
            (account["account_id"],),
        ).fetchall()
        _touch(conn, account["account_id"])
        data = []
        for row in rows[offset:offset + limit]:
            item = _person_dict(row)
            item["connected_at"] = row["connected_at"]
            data.append(item)
    return {"total": len(rows), "page": page, "limit": limit, "data": data}


def _invitation_dict(conn: Any, row: Any) -> dict[str, Any]:
    d = dict(row)
    person = conn.execute("SELECT * FROM linkedin_people WHERE person_id = ?", (d["person_id"],)).fetchone()
    return {
        "id": d["id"],
        "person_id": d["person_id"],
        "person": _person_dict(person) if person else None,
        "direction": d.get("direction") or "sent",
        "status": d.get("status"),
        "message": d.get("message"),
        "created_at": d.get("created_at"),
    }


def list_invitations(
    key: str,
    direction: str | None = None,
    page: int = 1,
    limit: int = 25,
    account_id: str | int | None = None,
) -> dict[str, Any]:
    page = max(1, int(page or 1))
    limit = max(1, min(int(limit or 25), 100))
    offset = (page - 1) * limit
    with db() as conn:
        account = _resolve_account(conn, key, account_id)
        params: list[Any] = [account["account_id"]]
        where = "account_id = ?"
        if direction:
            where += " AND direction = ?"
            params.append(direction)
        rows = conn.execute(
            f"SELECT * FROM account_invitations WHERE {where} AND status = 'pending' "
            "ORDER BY created_at DESC, id DESC",
            params,
        ).fetchall()
        _touch(conn, account["account_id"])
        data = [_invitation_dict(conn, r) for r in rows[offset:offset + limit]]
    return {"total": len(rows), "page": page, "limit": limit, "data": data}


def send_invitation(
    key: str,
    person_id: str | int | None = None,
    message: str | None = None,
    account_id: str | int | None = None,
) -> dict[str, Any]:
    pid = str(person_id or "").strip()
    if not pid:
        raise ServiceError("validation_error", "person_id is required", 422)
    with db() as conn:
        account = _resolve_account(conn, key, account_id)
        _sync_directory(conn)
        person = conn.execute("SELECT * FROM linkedin_people WHERE person_id = ?", (pid,)).fetchone()
        if person is None:
            raise NotFoundError("person_not_found", f"person {person_id} not found")
        existing = conn.execute(
            "SELECT * FROM account_invitations WHERE account_id = ? AND person_id = ? AND direction = 'sent'",
            (account["account_id"], pid),
        ).fetchone()
        if existing:
            return _invitation_dict(conn, existing)
        _check_usage(conn, account["account_id"], "connection_requests")
        cur = conn.execute(
            "INSERT INTO account_invitations (account_id, person_id, message, direction, status, created_at) "
            "VALUES (?, ?, ?, 'sent', 'pending', ?)",
            (account["account_id"], pid, message, now_iso()),
        )
        _record_usage(conn, account["account_id"], "connection_requests")
        row = conn.execute("SELECT * FROM account_invitations WHERE id = ?", (cur.lastrowid,)).fetchone()
        return _invitation_dict(conn, row)


def _unread_count(conn: Any, conversation_id: int) -> int:
    last_out = conn.execute(
        "SELECT COALESCE(MAX(id), 0) FROM account_messages WHERE conversation_id = ? AND sender = 'account'",
        (conversation_id,),
    ).fetchone()[0]
    return int(conn.execute(
        "SELECT COUNT(*) FROM account_messages WHERE conversation_id = ? AND sender = 'person' AND id > ?",
        (conversation_id, last_out),
    ).fetchone()[0])


def _conversation_dict(conn: Any, row: Any) -> dict[str, Any]:
    d = dict(row)
    person = conn.execute("SELECT * FROM linkedin_people WHERE person_id = ?", (d["person_id"],)).fetchone()
    last = conn.execute(
        "SELECT * FROM account_messages WHERE conversation_id = ? ORDER BY id DESC LIMIT 1", (d["id"],)
    ).fetchone()
    return {
        "id": d["id"],
        "conversation_id": d["id"],
        "person_id": d["person_id"],
        "person": _person_dict(person) if person else None,
        "created_at": d.get("created_at"),
        "last_message_at": d.get("last_message_at"),
        "last_message": last["body"] if last else None,
        "last_sender": last["sender"] if last else None,
        "unread_count": _unread_count(conn, d["id"]),
    }


def list_conversations(
    key: str,
    page: int = 1,
    limit: int = 25,
    account_id: str | int | None = None,
) -> dict[str, Any]:
    page = max(1, int(page or 1))
    limit = max(1, min(int(limit or 25), 100))
    offset = (page - 1) * limit
    with db() as conn:
        account = _resolve_account(conn, key, account_id)
        rows = conn.execute(
            "SELECT * FROM account_conversations WHERE account_id = ? "
            "ORDER BY COALESCE(last_message_at, created_at) DESC, id DESC",
            (account["account_id"],),
        ).fetchall()
        _touch(conn, account["account_id"])
        data = [_conversation_dict(conn, r) for r in rows[offset:offset + limit]]
    return {"total": len(rows), "page": page, "limit": limit, "data": data}


def get_conversation(
    key: str,
    conversation_id: str | int,
    account_id: str | int | None = None,
) -> dict[str, Any]:
    try:
        convo_id = int(conversation_id)
    except (TypeError, ValueError):
        raise NotFoundError("conversation_not_found", f"conversation {conversation_id} not found")
    with db() as conn:
        account = _resolve_account(conn, key, account_id)
        row = conn.execute(
            "SELECT * FROM account_conversations WHERE id = ? AND account_id = ?",
            (convo_id, account["account_id"]),
        ).fetchone()
        if row is None:
            raise NotFoundError("conversation_not_found", f"conversation {conversation_id} not found")
        _touch(conn, account["account_id"])
        item = _conversation_dict(conn, row)
        messages = conn.execute(
            "SELECT * FROM account_messages WHERE conversation_id = ? ORDER BY id", (convo_id,)
        ).fetchall()
        item["messages"] = [
            {
                "id": m["id"],
                "sender": m["sender"],
                "from_me": m["sender"] == "account",
                "body": m["body"],
                "text": m["body"],
                "created_at": m["created_at"],
            }
            for m in messages
        ]
    return item


def send_message(
    key: str,
    person_id: str | int | None = None,
    message: str | None = None,
    conversation_id: str | int | None = None,
    account_id: str | int | None = None,
) -> dict[str, Any]:
    body = (message or "").strip()
    if not body:
        raise ServiceError("validation_error", "message is required", 422)
    with db() as conn:
        account = _resolve_account(conn, key, account_id)
        _sync_directory(conn)
        convo = None
        pid = str(person_id or "").strip()
        if conversation_id not in (None, ""):
            try:
                convo = conn.execute(
                    "SELECT * FROM account_conversations WHERE id = ? AND account_id = ?",
                    (int(conversation_id), account["account_id"]),
                ).fetchone()
            except (TypeError, ValueError):
                convo = None
            if convo is None:
                raise NotFoundError("conversation_not_found", f"conversation {conversation_id} not found")
            pid = convo["person_id"]
        if not pid:
            raise ServiceError("validation_error", "person_id or conversation_id is required", 422)
        person = conn.execute("SELECT * FROM linkedin_people WHERE person_id = ?", (pid,)).fetchone()
        if person is None:
            raise NotFoundError("person_not_found", f"person {pid} not found")
        allowed = conn.execute(
            "SELECT 1 FROM account_connections WHERE account_id = ? AND person_id = ? "
            "UNION SELECT 1 FROM account_invitations WHERE account_id = ? AND person_id = ? AND direction = 'sent'",
            (account["account_id"], pid, account["account_id"], pid),
        ).fetchone()
        if allowed is None:
            raise ServiceError("not_connected", "you can only message connections or invited people", 403)
        _check_usage(conn, account["account_id"], "messages")
        if convo is None:
            convo = conn.execute(
                "SELECT * FROM account_conversations WHERE account_id = ? AND person_id = ?",
                (account["account_id"], pid),
            ).fetchone()
            if convo is None:
                cur = conn.execute(
                    "INSERT INTO account_conversations (account_id, person_id, created_at, last_message_at) "
                    "VALUES (?, ?, ?, ?)",
                    (account["account_id"], pid, now_iso(), now_iso()),
                )
                convo = conn.execute(
                    "SELECT * FROM account_conversations WHERE id = ?", (cur.lastrowid,)
                ).fetchone()
        now = now_iso()
        cur = conn.execute(
            "INSERT INTO account_messages (conversation_id, account_id, sender, body, created_at) "
            "VALUES (?, ?, 'account', ?, ?)",
            (convo["id"], account["account_id"], body, now),
        )
        conn.execute(
            "UPDATE account_conversations SET last_message_at = ? WHERE id = ?", (now, convo["id"])
        )
        _record_usage(conn, account["account_id"], "messages")
        return {
            "id": cur.lastrowid,
            "conversation_id": convo["id"],
            "person_id": pid,
            "sender": "account",
            "from_me": True,
            "body": body,
            "text": body,
            "created_at": now,
        }


def search_posts(
    key: str,
    q: str | None = None,
    posted: str | None = None,
    sort: str = "latest",
    from_person_id: str | None = None,
    page: int = 1,
    limit: int = 10,
    account_id: str | int | None = None,
) -> dict[str, Any]:
    page = max(1, int(page or 1))
    limit = max(1, min(int(limit or 10), 50))
    offset = (page - 1) * limit
    with db() as conn:
        account = _resolve_account(conn, key, account_id)
        _sync_directory(conn)
        rows = conn.execute("SELECT * FROM linkedin_posts").fetchall()
        data = [_post_dict(conn, r) for r in rows]
        needle = (q or "").strip().lower()
        if needle:
            data = [
                p for p in data
                if needle in (p.get("text") or "").lower()
                or needle in (p.get("author_name") or "").lower()
                or needle in (p.get("author_headline") or "").lower()
            ]
        if from_person_id:
            data = [p for p in data if p.get("author_person_id") == str(from_person_id)]
        if posted:
            now = _now()
            delta = {
                "24h": timedelta(hours=24), "week": timedelta(days=7), "month": timedelta(days=30),
                "7d": timedelta(days=7), "30d": timedelta(days=30),
            }.get(str(posted).lower())
            if delta is not None:
                cutoff = _iso(now - delta)
                data = [p for p in data if (p.get("posted_at") or "") >= cutoff]
        if sort == "top":
            data.sort(key=lambda p: -((p.get("likes") or 0) + 2 * (p.get("comments") or 0)))
        else:
            data.sort(key=lambda p: p.get("posted_at") or "", reverse=True)
        _touch(conn, account["account_id"])
        total = len(data)
        page_data = data[offset:offset + limit]
    return {"total": total, "page": page, "limit": limit, "data": page_data}


def get_post(key: str, post_id: str) -> dict[str, Any]:
    with db() as conn:
        ensure_account(conn, key)
        _sync_directory(conn)
        row = conn.execute("SELECT * FROM linkedin_posts WHERE post_id = ?", (str(post_id),)).fetchone()
        if row is None:
            raise NotFoundError("post_not_found", f"post {post_id} not found")
        return _post_dict(conn, row)


def _require_post(conn: Any, post_id: str) -> Any:
    row = conn.execute("SELECT * FROM linkedin_posts WHERE post_id = ?", (str(post_id),)).fetchone()
    if row is None:
        raise NotFoundError("post_not_found", f"post {post_id} not found")
    return row


def get_post_reactions(
    key: str,
    post_id: str,
    account_id: str | int | None = None,
) -> dict[str, Any]:
    with db() as conn:
        account = _resolve_account(conn, key, account_id)
        _sync_directory(conn)
        post = _require_post(conn, post_id)
        people = conn.execute("SELECT * FROM linkedin_people ORDER BY person_id").fetchall()
        count = min(len(people), 5)
        seed = _hash_int(f"reactors:{post_id}", 1000)
        reactors = []
        for idx in range(count):
            person = people[(seed + idx * 3) % len(people)]
            reaction = list(sorted(REACTION_TYPES))[(seed + idx) % len(REACTION_TYPES)]
            item = _person_dict(person)
            item["reaction"] = reaction
            item["from_account"] = False
            reactors.append(item)
        own = conn.execute(
            "SELECT * FROM account_reactions WHERE account_id = ? AND post_id = ?",
            (account["account_id"], str(post_id)),
        ).fetchone()
        if own:
            reactors.append({
                "person_id": account["account_id"],
                "public_id": account["account_id"],
                "id": account["account_id"],
                "name": account["name"],
                "headline": account["headline"],
                "reaction": own["reaction"],
                "from_account": True,
            })
        _touch(conn, account["account_id"])
        return {"post_id": str(post_id), "total": len(reactors), "reaction_count": len(reactors), "data": reactors}


def react_to_post(
    key: str,
    post_id: str,
    reaction: str = "like",
    account_id: str | int | None = None,
) -> dict[str, Any]:
    kind = (reaction or "like").strip().lower()
    if kind not in REACTION_TYPES:
        raise ServiceError("validation_error", f"reaction must be one of {', '.join(sorted(REACTION_TYPES))}", 422)
    with db() as conn:
        account = _resolve_account(conn, key, account_id)
        _require_post(conn, post_id)
        existing = conn.execute(
            "SELECT reaction FROM account_reactions WHERE account_id = ? AND post_id = ?",
            (account["account_id"], str(post_id)),
        ).fetchone()
        conn.execute(
            "INSERT INTO account_reactions (account_id, post_id, reaction, created_at) VALUES (?, ?, ?, ?) "
            "ON CONFLICT(account_id, post_id) DO UPDATE SET reaction = excluded.reaction, created_at = excluded.created_at",
            (account["account_id"], str(post_id), kind, now_iso()),
        )
        if existing is None:
            conn.execute("UPDATE linkedin_posts SET likes = COALESCE(likes, 0) + 1 WHERE post_id = ?", (str(post_id),))
        _touch(conn, account["account_id"])
        return {"post_id": str(post_id), "reaction": kind, "reacted": True, "account_id": account["account_id"]}


def comment_on_post(
    key: str,
    post_id: str,
    comment: str,
    account_id: str | int | None = None,
) -> dict[str, Any]:
    text = (comment or "").strip()
    if not text:
        raise ServiceError("validation_error", "comment is required", 422)
    with db() as conn:
        account = _resolve_account(conn, key, account_id)
        _require_post(conn, post_id)
        now = now_iso()
        cur = conn.execute(
            "INSERT INTO account_comments (account_id, post_id, comment, created_at) VALUES (?, ?, ?, ?)",
            (account["account_id"], str(post_id), text, now),
        )
        conn.execute("UPDATE linkedin_posts SET comments = COALESCE(comments, 0) + 1 WHERE post_id = ?", (str(post_id),))
        _touch(conn, account["account_id"])
        return {
            "id": cur.lastrowid,
            "post_id": str(post_id),
            "comment": text,
            "body": text,
            "author": account.get("name"),
            "account_id": account["account_id"],
            "created_at": now,
        }


def save_job(key: str, job_id: str | int, account_id: str | int | None = None) -> dict[str, Any]:
    try:
        jid = int(job_id)
    except (TypeError, ValueError):
        raise ServiceError("validation_error", "job_id must be an integer", 422)
    with db() as conn:
        account = _resolve_account(conn, key, account_id)
        job = conn.execute("SELECT job_id FROM jobs WHERE job_id = ?", (jid,)).fetchone()
        if job is None:
            raise NotFoundError("job_not_found", f"job {jid} not found")
        conn.execute(
            "INSERT OR IGNORE INTO account_saved_jobs (account_id, job_id, saved_at) VALUES (?, ?, ?)",
            (account["account_id"], jid, now_iso()),
        )
        _touch(conn, account["account_id"])
        return {"saved": True, "job_id": jid, "account_id": account["account_id"]}


def list_saved_jobs(key: str, account_id: str | int | None = None) -> dict[str, Any]:
    with db() as conn:
        account = _resolve_account(conn, key, account_id)
        rows = conn.execute(
            "SELECT s.job_id, s.saved_at, j.title, j.company_name, j.location "
            "FROM account_saved_jobs s LEFT JOIN jobs j ON j.job_id = s.job_id "
            "WHERE s.account_id = ? ORDER BY s.saved_at DESC",
            (account["account_id"],),
        ).fetchall()
        return {"total": len(rows), "data": [dict(r) for r in rows]}
