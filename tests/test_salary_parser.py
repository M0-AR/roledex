from app.collector.normalize import (
    annualize_usd,
    detect_currency,
    parse_salary,
    parse_salary_from_text,
)


def test_annual_range():
    out = parse_salary("$120,000 - $150,000 per year")
    assert out == {
        "salary_min": 120000.0, "salary_max": 150000.0,
        "salary_currency": "USD", "salary_period": "year",
    }


def test_short_k_range():
    out = parse_salary("$120K–$150K/yr")
    assert out["salary_min"] == 120000.0
    assert out["salary_max"] == 150000.0
    assert out["salary_currency"] == "USD"
    assert out["salary_period"] == "year"


def test_gbp_range_to():
    out = parse_salary("£60,000 to £70,000 a year")
    assert out["salary_min"] == 60000.0
    assert out["salary_max"] == 70000.0
    assert out["salary_currency"] == "GBP"
    assert out["salary_period"] == "year"


def test_hourly_range():
    out = parse_salary("$60 - $80 per hour")
    assert out["salary_min"] == 60.0
    assert out["salary_max"] == 80.0
    assert out["salary_currency"] == "USD"
    assert out["salary_period"] == "hour"


def test_single_euro_k():
    out = parse_salary("€80k")
    assert out["salary_min"] == 80000.0
    assert out["salary_max"] == 80000.0
    assert out["salary_currency"] == "EUR"
    assert out["salary_period"] == "year"


def test_explicit_code_and_annual():
    out = parse_salary("Annual salary: USD 100,000")
    assert out["salary_currency"] == "USD"
    assert out["salary_period"] == "year"
    assert out["salary_min"] == 100000.0


def test_eur_suffix():
    out = parse_salary("Salary: 90,000 - 110,000 EUR annually")
    assert out["salary_currency"] == "EUR"
    assert out["salary_period"] == "year"
    assert out["salary_min"] == 90000.0
    assert out["salary_max"] == 110000.0


def test_cad_per_annum():
    out = parse_salary("CAD 130,000 per annum")
    assert out["salary_currency"] == "CAD"
    assert out["salary_period"] == "year"
    assert out["salary_min"] == 130000.0


def test_hr_rate():
    out = parse_salary("Pay: $25/hr")
    assert out["salary_currency"] == "USD"
    assert out["salary_period"] == "hour"
    assert out["salary_min"] == 25.0


def test_ote_infers_year():
    out = parse_salary("OTE $200,000")
    assert out["salary_currency"] == "USD"
    assert out["salary_period"] == "year"


def test_401k_not_a_salary():
    assert parse_salary_from_text("We offer 401k matching and 20 days PTO.") is None


def test_years_not_a_salary():
    assert parse_salary_from_text("This is a 1-2 year contract.") is None


def test_description_salary_sentence():
    text = (
        "About the role: you will build data pipelines.\n"
        "The base pay range for this role is $140,000 - $170,000. "
        "Benefits include health insurance and 401k."
    )
    out = parse_salary_from_text(text)
    assert out is not None
    assert out["salary_min"] == 140000.0
    assert out["salary_max"] == 170000.0
    assert out["salary_currency"] == "USD"
    assert out["salary_period"] == "year"


def test_no_cue_rejected_in_text_mode():
    assert parse_salary("We have 25 engineers", require_cue=True) is None


def test_currency_detection():
    assert detect_currency("Salary 1000 CAD") == "CAD"
    assert detect_currency("Salary 1000 C$") == "CAD"
    assert detect_currency("Salary 1000 €") == "EUR"
    assert detect_currency("Salary 1000") is None


def test_annualize_year():
    assert annualize_usd(120000, 150000, "USD", "year") == (120000.0, 150000.0)


def test_annualize_hourly():
    low, high = annualize_usd(60, 80, "USD", "hour")
    assert low == 124800.0
    assert high == 166400.0


def test_annualize_monthly_eur():
    low, high = annualize_usd(5000, 6000, "EUR", "month")
    assert low == 64800.0
    assert high == 77760.0


def test_annualize_unknown_currency():
    assert annualize_usd(100000, 120000, "XYZ", "year") == (None, None)
