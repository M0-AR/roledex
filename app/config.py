from pathlib import Path
from pydantic_settings import BaseSettings, SettingsConfigDict

BASE_DIR = Path(__file__).resolve().parent.parent


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_file=str(BASE_DIR / ".env"),
        env_prefix="ROLEDEX_",
        extra="ignore",
    )

    app_name: str = "Roledex"
    host: str = "127.0.0.1"
    port: int = 8000
    data_dir: Path = BASE_DIR / "data"
    db_path: Path | None = None

    auth_required: bool = False
    api_key: str = "lf_local"
    public_url: str | None = None
    mcp_audience: str = "roledex-mcp"
    mcp_authorization_server: str | None = None
    rate_limit_per_minute: int = 600
    free_credits: int = 500
    credits_enabled: bool = True
    account_working_hours_only: bool = False

    webhooks_enabled: bool = True
    webhook_timeout_seconds: float = 5.0
    webhook_max_attempts: int = 3
    webhook_backoff_seconds: float = 0.25
    webhook_max_response_bytes: int = 4096
    webhook_secret_overlap_seconds: int = 86400
    webhook_outbox_claim_timeout_seconds: int = 300
    job_retention_days: int = 0
    job_event_retention_days: int = 0
    webhook_delivery_retention_days: int = 0
    export_retention_days: int = 0
    retention_interval_minutes: int = 360

    redact: bool = True

    collect_interval_minutes: int = 30
    scheduler_enabled: bool = True
    request_delay_min: float = 2.5
    request_delay_max: float = 5.0
    robots_policy: str = "warn"
    detail_budget_per_run: int = 100
    max_pages_per_run: int = 10
    max_jobs_per_run: int = 200
    detail_refresh_days: int = 7

    export_hour_utc: int = 0
    export_minute_utc: int = 30
    dataset_finalize_delay_days: int = 2
    sample_size: int = 1000

    ollama_url: str | None = None
    ollama_model: str = "qwen3:8b"
    llm_base_url: str | None = None
    llm_api_key: str | None = None
    llm_model: str | None = None

    @property
    def db(self) -> Path:
        return self.db_path or (self.data_dir / "roledex.db")

    @property
    def public_base_url(self) -> str:
        return (self.public_url or f"http://{self.host}:{self.port}").rstrip("/")

    @property
    def mcp_resource_url(self) -> str:
        return f"{self.public_base_url}/mcp"

    @property
    def mcp_authorization_server_url(self) -> str:
        return (self.mcp_authorization_server or self.public_base_url).rstrip("/")

    @property
    def mcp_resource_metadata_url(self) -> str:
        return f"{self.public_base_url}/.well-known/oauth-protected-resource/mcp"

    @property
    def days_dir(self) -> Path:
        return self.data_dir / "days"

    @property
    def exports_dir(self) -> Path:
        return self.data_dir / "exports"


settings = Settings()
