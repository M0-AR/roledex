import hashlib
import json
import re
from typing import Any

FX_TO_USD: dict[str, float] = {
    "USD": 1.0, "EUR": 1.08, "GBP": 1.27, "CAD": 0.73, "AUD": 0.66, "NZD": 0.61,
    "INR": 0.012, "JPY": 0.0064, "CNY": 0.14, "CHF": 1.13, "SEK": 0.095,
    "NOK": 0.092, "DKK": 0.145, "PLN": 0.25, "CZK": 0.043, "HUF": 0.0028,
    "RON": 0.22, "BGN": 0.55, "BRL": 0.18, "MXN": 0.055, "ARS": 0.0008,
    "CLP": 0.0011, "COP": 0.00025, "PEN": 0.27, "SGD": 0.75, "HKD": 0.128,
    "TWD": 0.031, "KRW": 0.00072, "AED": 0.27, "SAR": 0.27, "QAR": 0.27,
    "ILS": 0.27, "TRY": 0.03, "ZAR": 0.055, "NGN": 0.00065, "KES": 0.0077,
    "EGP": 0.02, "PKR": 0.0036, "BDT": 0.0084, "IDR": 0.000062, "MYR": 0.23,
    "PHP": 0.017, "VND": 0.00004, "THB": 0.029, "RUB": 0.011, "UAH": 0.024,
    "KZT": 0.002, "RSD": 0.0092, "HRK": 0.143, "ISK": 0.0072,
}

CURRENCY_CODES = sorted(FX_TO_USD.keys(), key=len, reverse=True)

PREFIX_SYMBOLS = [
    ("CA$", "CAD"), ("C$", "CAD"), ("AU$", "AUD"), ("A$", "AUD"), ("NZ$", "NZD"),
    ("HK$", "HKD"), ("S$", "SGD"), ("SG$", "SGD"), ("R$", "BRL"), ("MX$", "MXN"),
    ("US$", "USD"), ("CN¥", "CNY"), ("JP¥", "JPY"),
]

SYMBOL_TO_CURRENCY = {
    "$": "USD", "€": "EUR", "£": "GBP", "₹": "INR", "¥": "JPY", "₩": "KRW",
    "₪": "ILS", "₽": "RUB", "₴": "UAH", "₺": "TRY", "₦": "NGN", "₨": "PKR",
    "฿": "THB", "₫": "VND", "₱": "PHP", "RM": "MYR",
}

PERIOD_PATTERNS = [
    ("year", r"\b(?:per\s+(?:year|annum)|a\s+year|annual(?:ly|ized)?|yearly|p\.?\s?a\.?|/\s*(?:yr|year)|per\s+yr)\b"),
    ("month", r"\b(?:per\s+month|a\s+month|monthly|/\s*(?:mo|month)|pcm)\b"),
    ("week", r"\b(?:per\s+week|a\s+week|weekly|/\s*(?:wk|week))\b"),
    ("day", r"\b(?:per\s+day|a\s+day|daily|/\s*(?:day))\b"),
    ("hour", r"\b(?:per\s+hour|an\s+hour|hourly|/\s*(?:hr|hour)|hrly)\b"),
]

PERIOD_MULTIPLIER = {"hour": 2080.0, "day": 260.0, "week": 52.0, "month": 12.0, "year": 1.0}

NUM_RE = re.compile(
    r"(?<![A-Za-z0-9])(\d{1,3}(?:[,\s]\d{2,3})+(?:\.\d+)?|\d+(?:\.\d+)?)\s*([kKmM])?(?![A-Za-z0-9])"
)
RANGE_CONNECTOR_RE = re.compile(r"^\s*(?:-|–|—|to|until)\s*$", re.I)
SALARY_CUE_RE = re.compile(
    r"(salary|salaries|\bpay\b|\bpaid\b|compensation|wage|remuneration|base pay|pay range|salary range|"
    r"hourly|annually|per hour|per year|per month|per week|/hr|/yr|/\s*mo\b|ote\b|on[- ]target|"
    r"\brate\b|day rate|yearly|monthly|weekly|p\.a\.|per annum|a year|an hour)",
    re.I,
)


def detect_currency(text: str) -> str | None:
    if not text:
        return None
    for prefix, code in PREFIX_SYMBOLS:
        if prefix in text:
            return code
    for code in CURRENCY_CODES:
        if re.search(rf"(?<![A-Za-z]){code}(?![A-Za-z])", text, re.I):
            return code
    for sym, code in SYMBOL_TO_CURRENCY.items():
        if sym in text:
            return code
    return None


def detect_period(text: str) -> str | None:
    low = text.lower()
    for period, pattern in PERIOD_PATTERNS:
        if re.search(pattern, low):
            return period
    return None


def _to_number(raw: str, suffix: str | None) -> float:
    cleaned = re.sub(r"[,\s]", "", raw)
    try:
        value = float(cleaned)
    except ValueError:
        return 0.0
    if suffix:
        s = suffix.lower()
        if s == "k":
            value *= 1_000
        elif s == "m":
            value *= 1_000_000
    return value


def _number_matches(text: str) -> list[tuple[float, int, int, str]]:
    found = []
    for m in NUM_RE.finditer(text):
        token = m.group(0).strip().lower()
        if token.startswith("401"):
            continue
        value = _to_number(m.group(1), m.group(2))
        if value <= 0:
            continue
        found.append((value, m.start(), m.end(), m.group(0)))
    return found


def _strip_currency(text: str) -> str:
    for prefix, _ in PREFIX_SYMBOLS:
        text = text.replace(prefix, " ")
    for sym in SYMBOL_TO_CURRENCY:
        text = text.replace(sym, " ")
    for code in CURRENCY_CODES:
        text = re.sub(rf"(?<![A-Za-z]){code}(?![A-Za-z])", " ", text, flags=re.I)
    return text


def parse_salary(text: str | None, require_cue: bool = False) -> dict[str, Any] | None:
    if not text or not isinstance(text, str):
        return None
    text = text[:1500]
    currency = detect_currency(text)
    period = detect_period(text)
    if require_cue and currency is None and period is None:
        return None
    nums = _number_matches(text)
    if not nums:
        return None
    usable = [n for n in nums if 1 <= n[0] <= 10_000_000]
    if not usable:
        return None
    first = usable[0]
    second = None
    if len(usable) > 1:
        between = _strip_currency(text[first[2]:usable[1][1]])
        if RANGE_CONNECTOR_RE.match(between):
            second = usable[1]
    if second is not None:
        low, high = sorted([first[0], second[0]])
    else:
        low = high = first[0]
    if low < 10 and currency is None:
        return None
    if period is None:
        period = "year" if high >= 1000 else None
    return {
        "salary_min": round(low, 2),
        "salary_max": round(high, 2),
        "salary_currency": currency,
        "salary_period": period,
    }


def parse_salary_from_text(description: str | None) -> dict[str, Any] | None:
    if not description:
        return None
    windows = re.split(r"(?<=[.!?])\s+|\n+", description)
    for sentence in windows:
        if len(sentence) > 600:
            sentence = sentence[:600]
        if not SALARY_CUE_RE.search(sentence) or not re.search(r"\d", sentence):
            continue
        parsed = parse_salary(sentence, require_cue=True)
        if parsed and parsed["salary_max"] and parsed["salary_max"] >= 1000:
            if parsed["salary_period"] in (None, "year", "month", "hour", "day", "week"):
                return parsed
    return None


def annualize_usd(
    salary_min: float | None,
    salary_max: float | None,
    currency: str | None,
    period: str | None,
) -> tuple[float | None, float | None]:
    if salary_max is None and salary_min is None:
        return None, None
    if period is None:
        top = salary_max or salary_min or 0
        period = "year" if top >= 1000 else "hour"
    multiplier = PERIOD_MULTIPLIER.get(period)
    rate = FX_TO_USD.get((currency or "USD").upper())
    if multiplier is None or rate is None:
        return None, None
    low = salary_min * multiplier * rate if salary_min is not None else None
    high = salary_max * multiplier * rate if salary_max is not None else None
    return (
        round(low, 2) if low is not None else None,
        round(high, 2) if high is not None else None,
    )


COUNTRIES: dict[str, str] = {
    "united states": "US", "united states of america": "US", "usa": "US", "u.s.": "US",
    "u.s.a.": "US", "us": "US", "america": "US",
    "united kingdom": "GB", "uk": "GB", "great britain": "GB", "england": "GB",
    "scotland": "GB", "wales": "GB", "northern ireland": "GB",
    "canada": "CA", "australia": "AU", "new zealand": "NZ", "india": "IN",
    "germany": "DE", "deutschland": "DE", "france": "FR", "spain": "ES", "italy": "IT",
    "netherlands": "NL", "the netherlands": "NL", "belgium": "BE", "austria": "AT",
    "switzerland": "CH", "sweden": "SE", "norway": "NO", "denmark": "DK",
    "finland": "FI", "ireland": "IE", "portugal": "PT", "poland": "PL",
    "czechia": "CZ", "czech republic": "CZ", "slovakia": "SK", "hungary": "HU",
    "romania": "RO", "bulgaria": "BG", "greece": "GR", "turkey": "TR", "türkiye": "TR",
    "israel": "IL", "saudi arabia": "SA", "united arab emirates": "AE", "uae": "AE",
    "qatar": "QA", "kuwait": "KW", "egypt": "EG", "morocco": "MA", "nigeria": "NG",
    "kenya": "KE", "south africa": "ZA", "ghana": "GH", "brazil": "BR", "mexico": "MX",
    "argentina": "AR", "chile": "CL", "colombia": "CO", "peru": "PE", "uruguay": "UY",
    "china": "CN", "japan": "JP", "south korea": "KR", "korea": "KR", "taiwan": "TW",
    "hong kong": "HK", "singapore": "SG", "malaysia": "MY", "indonesia": "ID",
    "philippines": "PH", "thailand": "TH", "vietnam": "VN", "viet nam": "VN",
    "pakistan": "PK", "bangladesh": "BD", "sri lanka": "LK", "russia": "RU",
    "ukraine": "UA", "belarus": "BY", "kazakhstan": "KZ", "lithuania": "LT",
    "latvia": "LV", "estonia": "EE", "croatia": "HR", "serbia": "RS", "slovenia": "SI",
    "bosnia and herzegovina": "BA", "luxembourg": "LU", "iceland": "IS", "cyprus": "CY",
    "malta": "MT", "tunisia": "TN", "algeria": "DZ", "ethiopia": "ET", "tanzania": "TZ",
    "uganda": "UG", "cameroon": "CM", "senegal": "SN", "ivory coast": "CI",
    "côte d'ivoire": "CI", "jordan": "JO", "lebanon": "LB", "iraq": "IQ", "iran": "IR",
    "oman": "OM", "bahrain": "BH", "nepal": "NP", "myanmar": "MM", "cambodia": "KH",
    "mongolia": "MN", "venezuela": "VE", "ecuador": "EC", "bolivia": "BO",
    "paraguay": "PY", "costa rica": "CR", "panama": "PA", "guatemala": "GT",
    "dominican republic": "DO", "puerto rico": "PR", "jamaica": "JM",
    "trinidad and tobago": "TT",
}

US_STATES = {
    "AL", "AK", "AZ", "AR", "CA", "CO", "CT", "DE", "FL", "GA", "HI", "ID", "IL",
    "IN", "IA", "KS", "KY", "LA", "ME", "MD", "MA", "MI", "MN", "MS", "MO", "MT",
    "NE", "NV", "NH", "NJ", "NM", "NY", "NC", "ND", "OH", "OK", "OR", "PA", "RI",
    "SC", "SD", "TN", "TX", "UT", "VT", "VA", "WA", "WV", "WI", "WY", "DC",
}
CA_PROVINCES = {"AB", "BC", "MB", "NB", "NL", "NS", "NT", "NU", "ON", "PE", "QC", "SK"}
AU_STATES = {"NSW", "VIC", "QLD", "WA", "SA", "TAS", "ACT", "NT"}

WORKPLACE_PATTERNS = [
    ("remote", r"\bremote\b"),
    ("hybrid", r"\bhybrid\b"),
    ("on-site", r"\bon[-\s]?site\b"),
]


def parse_location(location: str | None) -> dict[str, Any]:
    out: dict[str, Any] = {
        "location": location, "city": None, "region": None,
        "country_code": None, "workplace_type": None,
    }
    if not location:
        return out
    text = location.strip()
    low = text.lower()
    for wt, pattern in WORKPLACE_PATTERNS:
        if re.search(pattern, low):
            out["workplace_type"] = wt
            text = re.sub(pattern, " ", text, flags=re.I)
    text = re.sub(r"[()\[\]]", " ", text)
    text = re.sub(r"\s+", " ", text).strip(" ,;-")
    parts = [p.strip(" .-") for p in re.split(r"[,·|/]", text) if p.strip(" .-")]
    if not parts:
        return out
    last = parts[-1].lower()
    country = COUNTRIES.get(last)
    if country:
        out["country_code"] = country
        parts = parts[:-1]
    if parts:
        out["city"] = parts[0] or None
        if len(parts) > 1:
            out["region"] = parts[-1] or None
    if out["country_code"] is None:
        region_token = (out["region"] or "").strip().upper()
        region_raw = (out["region"] or "").strip()
        if region_token in US_STATES:
            out["country_code"] = "US"
        elif region_raw in CA_PROVINCES:
            out["country_code"] = "CA"
        elif region_token in AU_STATES:
            out["country_code"] = "AU"
    if out["city"] and out["city"].lower() in {"worldwide", "anywhere"}:
        out["city"] = None
    return out


SENIORITY_MAP = {
    "entry level": "Entry level",
    "associate": "Associate",
    "mid-senior level": "Mid-Senior level",
    "director": "Director",
    "executive": "Executive",
    "internship": "Internship",
}


def normalize_seniority(raw: str | None, title: str | None = None) -> str | None:
    if raw:
        key = raw.strip().lower()
        if key in SENIORITY_MAP:
            return SENIORITY_MAP[key]
    if title:
        t = title.lower()
        if re.search(r"\b(intern|internship)\b", t):
            return "Internship"
        if re.search(r"\b(vp|vice president|chief|cto|ceo|cfo|coo|president|partner)\b", t):
            return "Executive"
        if re.search(r"\b(director|head of)\b", t):
            return "Director"
        if re.search(r"\b(entry|junior|jr\.?|graduate|trainee)\b", t):
            return "Entry level"
        if re.search(r"\b(senior|sr\.?|staff|principal|lead)\b", t):
            return "Mid-Senior level"
    return None


def normalize_employment_type(raw: str | None) -> str | None:
    if not raw:
        return None
    s = raw.strip().lower()
    if "full" in s:
        return "Full-time"
    if "part" in s:
        return "Part-time"
    if "intern" in s:
        return "Internship"
    if "contract" in s or "freelance" in s:
        return "Contract"
    if "temp" in s:
        return "Temporary"
    if "volunteer" in s:
        return "Volunteer"
    return raw.strip() or None


SKILLS: list[str] = [
    "Python", "Java", "JavaScript", "TypeScript", "C++", "C#", "Rust", "Golang",
    "Ruby", "PHP", "Swift", "Kotlin", "Scala", "Perl", "MATLAB", "Dart", "Elixir",
    "Lua", "Haskell", "SQL", "NoSQL", "GraphQL", "HTML", "CSS", "Sass", "Tailwind CSS",
    "React", "React Native", "Next.js", "Vue.js", "Nuxt.js", "Angular", "Svelte",
    "Node.js", "Express.js", "NestJS", "Django", "Flask", "FastAPI", "Spring Boot",
    "Laravel", "Rails", "Ruby on Rails", ".NET", "ASP.NET", "jQuery", "Redux",
    "Webpack", "Vite", "REST APIs", "Microservices", "API Design", "WebSockets",
    "gRPC", "AWS", "Azure", "Google Cloud", "GCP", "Kubernetes", "Docker", "Terraform",
    "Ansible", "Jenkins", "GitHub Actions", "GitLab CI", "CircleCI", "CI/CD", "Linux",
    "Unix", "Bash", "Shell", "Git", "Nginx", "Apache", "Serverless", "Lambda",
    "CloudFormation", "Helm", "Prometheus", "Grafana", "Datadog", "Splunk",
    "PostgreSQL", "MySQL", "SQLite", "SQL Server", "Oracle", "MongoDB", "Redis",
    "Elasticsearch", "Cassandra", "DynamoDB", "Snowflake", "BigQuery", "Redshift",
    "Databricks", "Apache Spark", "Spark", "Hadoop", "Kafka", "Apache Kafka",
    "Airflow", "Apache Airflow", "dbt", "Pandas", "NumPy", "SciPy", "Jupyter",
    "TensorFlow", "PyTorch", "Keras", "scikit-learn", "Machine Learning", "Deep Learning",
    "NLP", "Natural Language Processing", "Computer Vision", "Artificial Intelligence",
    "Generative AI", "LLMs",
    "Large Language Models", "LangChain", "RAG", "Prompt Engineering", "MLOps",
    "Data Engineering", "Data Science", "Data Analysis", "Data Warehousing", "ETL",
    "Business Intelligence", "Tableau", "Power BI", "Looker", "Excel", "VBA",
    "Statistics", "A/B Testing", "Experimentation", "Product Analytics", "Google Analytics",
    "Salesforce", "HubSpot", "SAP", "Workday", "ServiceNow", "Jira", "Confluence",
    "Zendesk", "Shopify", "WordPress", "Stripe", "Twilio", "Okta", "Auth0",
    "Agile", "Scrum", "Kanban", "DevOps", "SRE", "Site Reliability Engineering",
    "ITIL", "Project Management", "Program Management", "Product Management",
    "Product Design", "UX Design", "UI Design", "Figma", "Sketch", "Adobe XD",
    "Photoshop", "Illustrator", "InDesign", "After Effects", "Premiere Pro",
    "User Research", "Wireframing", "Prototyping", "Design Systems", "Accessibility",
    "SEO", "SEM", "Content Marketing", "Email Marketing", "Social Media Marketing",
    "Digital Marketing", "Google Ads", "Facebook Ads", "Marketing Analytics",
    "Copywriting", "Branding", "Public Relations", "Lead Generation", "Account Management",
    "Customer Success", "Customer Service", "Sales", "Salesforce CRM", "Negotiation",
    "Business Development", "Recruiting", "Sourcing", "Talent Acquisition",
    "Human Resources", "Payroll", "Onboarding", "Employee Relations", "Compensation",
    "Financial Analysis", "Financial Modeling", "Accounting", "Auditing", "Bookkeeping",
    "Budgeting", "Forecasting", "QuickBooks", "FP&A", "Tax", "Risk Management",
    "Compliance", "Corporate Finance", "Investment Banking", "Private Equity",
    "Venture Capital", "Portfolio Management", "Trading", "Blockchain", "Solidity",
    "Web3", "Cybersecurity", "Information Security", "Penetration Testing", "SIEM",
    "ISO 27001", "SOC 2", "GDPR", "NIST", "OWASP", "Network Security", "Cloud Security",
    "Incident Response", "Threat Intelligence", "Identity Management", "Zero Trust",
    "Supply Chain", "Logistics", "Operations", "Inventory Management", "Procurement",
    "Warehouse Management", "Lean", "Six Sigma", "Quality Assurance", "Quality Control",
    "Manufacturing", "CNC", "AutoCAD", "SolidWorks", "PLC", "IoT", "Robotics",
    "Embedded Systems", "Arduino", "Raspberry Pi", "PCB Design", "FPGA", "Verilog",
    "VHDL", "Civil Engineering", "Mechanical Engineering", "Electrical Engineering",
    "BIM", "Revit", "Structural Analysis", "Construction Management", "Safety Management",
    "Clinical Trials", "Nursing", "Patient Care", "HIPAA", "EMR", "EHR", "Pharmacy",
    "Medical Coding", "Healthcare Management", "Pharmacovigilance", "Regulatory Affairs",
    "Teaching", "Curriculum Development", "Instructional Design", "E-Learning",
    "Legal Research", "Contract Law", "Litigation", "Intellectual Property", "Paralegal",
    "Corporate Law", "Drafting", "Translation", "Technical Writing", "Editing",
    "Proofreading", "Content Creation", "Video Editing", "Photography", "Animation",
    "Game Development", "Unity", "Unreal Engine", "Blender", "Maya", "3D Modeling",
    "Technical Support", "Troubleshooting", "IT Support", "Active Directory", "Windows Server",
    "Networking", "TCP/IP", "VPN", "Firewalls", "Cisco", "VMware", "Citrix", "PowerShell",
    "Microsoft Office", "Microsoft Excel", "Microsoft Word", "Microsoft PowerPoint",
    "Google Workspace", "Slack", "Notion", "Asana", "Trello", "Monday.com", "Airtable",
    "Communication", "Leadership", "Team Management", "Mentoring", "Collaboration",
    "Problem Solving", "Critical Thinking", "Time Management", "Adaptability",
    "Stakeholder Management", "Presentation Skills", "Analytical Skills",
    "Strategic Planning", "Change Management", "Coaching", "Cross-functional Collaboration",
]

_SKILL_PATTERNS: list[tuple[str, re.Pattern[str]]] = [
    (skill, re.compile(r"(?<![A-Za-z0-9])" + re.escape(skill) + r"(?![A-Za-z0-9])", re.I))
    for skill in sorted(SKILLS, key=len, reverse=True)
]
_SKILL_ALIASES: dict[str, str] = {
    "nodejs": "Node.js", "node": "Node.js", "reactjs": "React", "nextjs": "Next.js",
    "vuejs": "Vue.js", "golang": "Golang", "postgres": "PostgreSQL", "k8s": "Kubernetes",
    "amazon web services": "AWS", "microsoft azure": "Azure", "google cloud platform": "GCP",
    "power bi": "Power BI", "powerbi": "Power BI", "google cloud": "Google Cloud",
    "gcp": "GCP", "sklearn": "scikit-learn", "ml": "Machine Learning",
    "ai": "Artificial Intelligence", "genai": "Generative AI", "ci cd": "CI/CD",
}


def extract_skills(text: str | None, title: str | None = None) -> list[str]:
    blob = f"{title or ''}\n{text or ''}"[:60_000]
    if not blob.strip():
        return []
    found: list[str] = []
    for skill, pattern in _SKILL_PATTERNS:
        if pattern.search(blob):
            found.append(skill)
    low = blob.lower()
    for alias, canonical in _SKILL_ALIASES.items():
        if canonical not in found and re.search(r"(?<![a-z0-9])" + re.escape(alias) + r"(?![a-z0-9])", low):
            found.append(canonical)
    return sorted(set(found))[:40]


EMAIL_RE = re.compile(r"[A-Za-z0-9._%+\-]+@[A-Za-z0-9.\-]+\.[A-Za-z]{2,}")
PROFILE_RE = re.compile(r"https?://(?:[a-z]{2,3}\.)?linkedin\.com/in/[^\s<>\"')]+", re.I)
PHONE_RE = re.compile(r"(?<![\d+])(?:\+?\d{1,3}[\s.\-]?)?(?:\(?\d{2,4}\)?[\s.\-]?){2,4}\d{2,4}(?!\d)")


def _phone_sub(match: re.Match[str]) -> str:
    digits = sum(c.isdigit() for c in match.group(0))
    if 9 <= digits <= 15:
        return "[redacted-phone]"
    return match.group(0)


def redact_text(text: str | None) -> str | None:
    if not text:
        return text
    text = PROFILE_RE.sub("[redacted-profile-url]", text)
    text = EMAIL_RE.sub("[redacted-email]", text)
    text = PHONE_RE.sub(_phone_sub, text)
    return text


def make_dedupe_hash(company_key: str | None, title: str | None, location: str | None) -> str:
    def norm(value: str | None) -> str:
        return re.sub(r"[^a-z0-9]+", " ", (value or "").lower()).strip()

    raw = "|".join([norm(company_key), norm(title), norm(location)])
    return hashlib.sha1(raw.encode("utf-8")).hexdigest()


QUALITY_WEIGHTS = {
    "title": 0.15, "company_name": 0.15, "location": 0.10, "description": 0.20,
    "posted_at": 0.10, "seniority": 0.05, "employment_type": 0.05, "salary_min": 0.10,
    "job_functions": 0.05, "skills": 0.05,
}


def quality_score(fields: dict[str, Any]) -> float:
    total = 0.0
    for key, weight in QUALITY_WEIGHTS.items():
        value = fields.get(key)
        if isinstance(value, (list, tuple)):
            present = len(value) > 0
        elif isinstance(value, str):
            present = bool(value.strip())
        else:
            present = value is not None
        if present:
            total += weight
    return round(total, 3)


def _maybe_json_list(value: Any) -> list[str]:
    if value is None:
        return []
    if isinstance(value, list):
        return [str(v) for v in value if v is not None]
    if isinstance(value, str):
        try:
            parsed = json.loads(value)
            if isinstance(parsed, list):
                return [str(v) for v in parsed if v is not None]
        except (ValueError, TypeError):
            pass
        return [value] if value.strip() else []
    return [str(value)]


def to_json_list(values: Any) -> str | None:
    items = _maybe_json_list(values)
    if not items:
        return None
    return json.dumps(items, ensure_ascii=False)


def normalize_card(card: dict[str, Any]) -> dict[str, Any]:
    location = card.get("location")
    loc = parse_location(location)
    posted = card.get("posted_at")
    posted_date = posted[:10] if posted else None
    return {
        "job_id": int(card["job_id"]),
        "title": (card.get("title") or "").strip() or None,
        "company_id": card.get("company_id"),
        "company_name": (card.get("company_name") or "").strip() or None,
        "company_slug": card.get("company_slug"),
        "company_logo_url": card.get("company_logo_url"),
        "location": location,
        "city": loc["city"],
        "region": loc["region"],
        "country_code": loc["country_code"],
        "workplace_type": loc["workplace_type"],
        "posted_at": posted_date,
        "posted_at_exact": posted if posted and "T" in posted else None,
        "seniority": normalize_seniority(None, card.get("title")),
        "source": "search",
    }


def normalize_detail(parsed: dict[str, Any], redact: bool = True) -> dict[str, Any]:
    title = (parsed.get("title") or "").strip() or None
    description = parsed.get("description_text") or parsed.get("description")
    description_html = parsed.get("description_html")
    if redact:
        description = redact_text(description)
        description_html = redact_text(description_html)
    loc = parse_location(parsed.get("location"))

    salary_min = parsed.get("salary_min")
    salary_max = parsed.get("salary_max")
    salary_currency = parsed.get("salary_currency")
    salary_period = parsed.get("salary_period")
    salary_raw = parsed.get("salary_raw")
    salary_source = None

    if salary_max is None and salary_min is None and salary_raw:
        parsed_salary = parse_salary(salary_raw)
        if parsed_salary:
            salary_min = parsed_salary["salary_min"]
            salary_max = parsed_salary["salary_max"]
            salary_currency = salary_currency or parsed_salary["salary_currency"]
            salary_period = salary_period or parsed_salary["salary_period"]
    if salary_max is not None or salary_min is not None:
        salary_source = "structured"
    else:
        text_salary = parse_salary_from_text(description)
        if text_salary:
            salary_min = text_salary["salary_min"]
            salary_max = text_salary["salary_max"]
            salary_currency = text_salary["salary_currency"]
            salary_period = text_salary["salary_period"]
            if not salary_raw and description:
                for match in NUM_RE.finditer(description):
                    if _to_number(match.group(1), match.group(2)) == salary_min:
                        start = max(0, match.start() - 40)
                        salary_raw = re.sub(r"\s+", " ", description[start:start + 160]).strip()
                        break
            salary_source = "description"

    annual_min, annual_max = annualize_usd(salary_min, salary_max, salary_currency, salary_period)

    job_functions = _maybe_json_list(parsed.get("job_functions"))
    industries = _maybe_json_list(parsed.get("industries"))
    industry_ids = _maybe_json_list(parsed.get("industry_ids"))
    skills = extract_skills(description, title)

    posted_exact = parsed.get("posted_at_exact") or parsed.get("date_posted")
    posted_at = posted_exact[:10] if posted_exact else None

    return {
        "title": title,
        "company_id": parsed.get("company_id"),
        "company_name": (parsed.get("company_name") or "").strip() or None,
        "company_slug": parsed.get("company_slug"),
        "company_logo_url": parsed.get("company_logo_url"),
        "location": parsed.get("location"),
        "city": loc["city"],
        "region": loc["region"],
        "country_code": loc["country_code"],
        "workplace_type": loc["workplace_type"] or parsed.get("workplace_type"),
        "seniority": normalize_seniority(parsed.get("seniority"), title),
        "employment_type": normalize_employment_type(parsed.get("employment_type")),
        "job_functions": to_json_list(job_functions),
        "industries": to_json_list(industries),
        "industry_ids": to_json_list(industry_ids),
        "posted_at": posted_at,
        "posted_at_exact": posted_exact,
        "description": description,
        "description_html": description_html,
        "salary_raw": salary_raw,
        "salary_min": salary_min,
        "salary_max": salary_max,
        "salary_currency": (salary_currency or None),
        "salary_period": salary_period,
        "salary_annual_usd_min": annual_min,
        "salary_annual_usd_max": annual_max,
        "salary_source": salary_source,
        "applicant_count": parsed.get("applicant_count"),
        "applicant_count_capped": parsed.get("applicant_count_capped"),
        "applicant_count_early": parsed.get("applicant_count_early"),
        "easy_apply": parsed.get("easy_apply"),
        "offsite_apply": parsed.get("offsite_apply"),
        "skills": to_json_list(skills),
        "detail_status": parsed.get("detail_status") or "full",
    }
