from app.collector.normalize import (
    extract_skills,
    make_dedupe_hash,
    normalize_card,
    normalize_detail,
    normalize_employment_type,
    normalize_seniority,
    parse_location,
    quality_score,
    redact_text,
)


def test_location_us_state():
    out = parse_location("San Francisco, CA")
    assert out["city"] == "San Francisco"
    assert out["region"] == "CA"
    assert out["country_code"] == "US"


def test_location_full_country():
    out = parse_location("London, England, United Kingdom")
    assert out["city"] == "London"
    assert out["region"] == "England"
    assert out["country_code"] == "GB"


def test_location_india():
    out = parse_location("Bengaluru, Karnataka, India")
    assert out["city"] == "Bengaluru"
    assert out["region"] == "Karnataka"
    assert out["country_code"] == "IN"


def test_location_remote_only():
    out = parse_location("Remote")
    assert out["workplace_type"] == "remote"
    assert out["city"] is None


def test_location_canada_province():
    out = parse_location("Toronto, ON, Canada")
    assert out["city"] == "Toronto"
    assert out["region"] == "ON"
    assert out["country_code"] == "CA"


def test_location_hybrid_suffix():
    out = parse_location("Austin, TX (Hybrid)")
    assert out["workplace_type"] == "hybrid"
    assert out["city"] == "Austin"
    assert out["region"] == "TX"
    assert out["country_code"] == "US"


def test_location_worldwide():
    out = parse_location("Worldwide")
    assert out["city"] is None
    assert out["country_code"] is None


def test_seniority_raw():
    assert normalize_seniority("Mid-Senior level") == "Mid-Senior level"
    assert normalize_seniority("Internship") == "Internship"


def test_seniority_title_fallback():
    assert normalize_seniority("Not Applicable", "Senior Data Engineer") == "Mid-Senior level"
    assert normalize_seniority(None, "Software Engineering Intern") == "Internship"
    assert normalize_seniority(None, "VP of Engineering") == "Executive"
    assert normalize_seniority(None, "Director of Product") == "Director"
    assert normalize_seniority(None, "Junior Developer") == "Entry level"


def test_employment_types():
    assert normalize_employment_type("Full-time") == "Full-time"
    assert normalize_employment_type("Contract") == "Contract"
    assert normalize_employment_type("Temporary") == "Temporary"
    assert normalize_employment_type("Internship") == "Internship"
    assert normalize_employment_type(None) is None


def test_skills_basic():
    skills = extract_skills(
        "We need Python, React and PostgreSQL experience; Docker/Kubernetes a plus.",
        "Backend Engineer",
    )
    for expected in ("Python", "React", "PostgreSQL", "Docker", "Kubernetes"):
        assert expected in skills


def test_skills_special_chars():
    skills = extract_skills("Looking for C++ and C# developers with REST APIs knowledge.")
    assert "C++" in skills
    assert "C#" in skills
    assert "REST APIs" in skills


def test_skills_aliases():
    skills = extract_skills("Experience with nodejs, k8s and postgres is required.")
    assert "Node.js" in skills
    assert "Kubernetes" in skills
    assert "PostgreSQL" in skills


def test_redaction_email_and_profile():
    text = "Contact john.doe@example.com or https://www.linkedin.com/in/john-doe-123"
    out = redact_text(text)
    assert "[redacted-email]" in out
    assert "[redacted-profile-url]" in out
    assert "john.doe@example.com" not in out


def test_redaction_phone():
    out = redact_text("Call +1 (415) 555-1234 for details")
    assert "[redacted-phone]" in out


def test_redaction_keeps_numbers():
    text = "We have 200 employees since 2015 and 3 offices."
    assert redact_text(text) == text


def test_dedupe_hash_stable():
    a = make_dedupe_hash("Acme Corp", "Senior Python Engineer", "New York, NY")
    b = make_dedupe_hash("acme-corp", "senior python engineer!", "new york ny")
    c = make_dedupe_hash("Acme Corp", "Data Scientist", "New York, NY")
    assert a == b
    assert a != c


def test_quality_score_full_and_empty():
    assert quality_score({}) == 0.0
    full = {
        "title": "Engineer", "company_name": "Acme", "location": "NYC",
        "description": "desc", "posted_at": "2026-12-01", "seniority": "Entry level",
        "employment_type": "Full-time", "salary_min": 100, "job_functions": ["Engineering"],
        "skills": ["Python"],
    }
    assert quality_score(full) == 1.0


def test_normalize_card():
    card = {
        "job_id": "4447868457", "title": "Data Engineer",
        "company_name": "Acme", "company_slug": "acme",
        "company_logo_url": None, "location": "Austin, TX (Hybrid)",
        "posted_at": "2026-12-18",
    }
    out = normalize_card(card)
    assert out["job_id"] == 4447868457
    assert out["workplace_type"] == "hybrid"
    assert out["country_code"] == "US"
    assert out["posted_at"] == "2026-12-18"
    assert out["source"] == "search"
    assert out["company_slug"] == "acme"


def test_normalize_detail_salary_from_description():
    parsed = {
        "title": "Backend Engineer",
        "company_name": "Acme",
        "location": "Remote",
        "seniority": "Mid-Senior level",
        "employment_type": "Full-time",
        "description_text": "The base pay range for this role is $140,000 - $170,000. Contact me at x@y.com.",
        "description_html": "<p>Pay $140,000 - $170,000 x@y.com</p>",
        "job_functions": ["Engineering"],
        "skills": [],
        "detail_status": "full",
    }
    out = normalize_detail(parsed, redact=True)
    assert out["salary_source"] == "description"
    assert out["salary_min"] == 140000.0
    assert out["salary_max"] == 170000.0
    assert out["salary_annual_usd_max"] == 170000.0
    assert "[redacted-email]" in out["description"]
    assert "x@y.com" not in out["description"]
    assert "$140,000" in out["salary_raw"]
    assert out["workplace_type"] == "remote"


def test_skills_no_single_letter_false_positive():
    skills = extract_skills("Join the R&D team and use Go for services.")
    assert "R" not in skills
    assert "Golang" not in skills


def test_normalize_detail_structured_salary_preferred():
    parsed = {
        "title": "Engineer", "company_name": "Acme", "location": "Berlin, Germany",
        "salary_min": 80000, "salary_max": 95000,
        "salary_currency": "EUR", "salary_period": "year",
        "salary_raw": "€80,000 - €95,000/yr",
        "description_text": "Great role. Salary $500,000 per year.",
        "detail_status": "full",
    }
    out = normalize_detail(parsed, redact=True)
    assert out["salary_source"] == "structured"
    assert out["salary_min"] == 80000
    assert out["salary_currency"] == "EUR"
    assert out["salary_annual_usd_min"] == 86400.0
    assert out["country_code"] == "DE"
