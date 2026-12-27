import os
import shutil
import tempfile
from pathlib import Path

_TMP = Path(tempfile.mkdtemp(prefix="roledex_test_"))
os.environ["ROLEDEX_DATA_DIR"] = str(_TMP / "data")
os.environ["ROLEDEX_SCHEDULER_ENABLED"] = "false"
os.environ["ROLEDEX_REQUEST_DELAY_MIN"] = "0"
os.environ["ROLEDEX_REQUEST_DELAY_MAX"] = "0"

import pytest


@pytest.fixture()
def fresh_db():
    from app.db import db, init_db

    init_db()
    with db() as conn:
        for table in (
            "jobs",
            "companies",
            "job_events",
            "job_provenance",
            "deletion_audit",
            "watchlists",
            "collector_state",
            "collector_runs",
            "webhook_endpoints",
            "webhook_deliveries",
            "webhook_outbox",
            "lead_lists",
            "leads",
            "api_keys",
            "api_rate_events",
            "quality_daily",
            "credit_events",
            "accounts",
            "account_usage",
            "linkedin_people",
            "linkedin_companies",
            "linkedin_company_employees",
            "linkedin_posts",
            "account_connections",
            "account_invitations",
            "account_conversations",
            "account_messages",
            "account_saved_jobs",
            "account_reactions",
            "account_comments",
            "company_follows",
        ):
            conn.execute(f"DELETE FROM {table}")
    from app.config import settings

    for path in (settings.days_dir, settings.exports_dir):
        shutil.rmtree(path, ignore_errors=True)
    yield
