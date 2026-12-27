from typing import Any

from pydantic import AliasChoices, BaseModel, Field


class JobListItem(BaseModel):
    job_id: int
    id: int | None = None
    url: str | None = None
    title: str | None = None
    company: dict[str, Any] | None = None
    salary: dict[str, Any] | None = None
    company_id: int | None = None
    company_name: str | None = None
    company_slug: str | None = None
    company_logo_url: str | None = None
    location: str | None = None
    city: str | None = None
    region: str | None = None
    country_code: str | None = None
    workplace_type: str | None = None
    seniority: str | None = None
    employment_type: str | None = None
    salary_min: float | None = None
    salary_max: float | None = None
    salary_currency: str | None = None
    salary_period: str | None = None
    salary_annual_usd_min: float | None = None
    salary_annual_usd_max: float | None = None
    posted_at: str | None = None
    posted_at_precision: str | None = None
    first_seen_at: str | None = None
    last_seen_at: str | None = None
    fetched_at: str | None = None
    closed_at: str | None = None
    easy_apply: bool | None = None
    applicant_count: int | None = None
    applicant_count_capped: bool | None = None
    applicant_count_early: bool | None = None
    skills: list[str] = Field(default_factory=list)
    quality_score: float | None = None
    repost_of: int | None = None
    detail_status: str | None = None
    source: str | None = None


class JobDetail(JobListItem):
    title_id: int | None = None
    geo_id: str | int | None = None
    job_functions: list[str] = Field(default_factory=list)
    industries: list[str] = Field(default_factory=list)
    industry_ids: list[str | int] = Field(default_factory=list)
    posted_at_exact: str | None = None
    description: str | None = None
    description_html: str | None = None
    salary_raw: str | None = None
    salary_source: str | None = None
    offsite_apply: bool | None = None
    dedupe_hash: str | None = None
    detail_fetched_at: str | None = None
    provenance: dict[str, Any] | None = None


class JobListResponse(BaseModel):
    total: int
    total_capped: bool = False
    page: int
    limit: int
    data: list[JobListItem]


class CompanyItem(BaseModel):
    company_id: int | None = None
    id: int | None = None
    slug: str | None = None
    name: str | None = None
    linkedin_url: str | None = None
    logo_url: str | None = None
    industry: str | None = None
    size: dict[str, Any] | None = None
    headquarters: dict[str, Any] | None = None
    size_min: int | None = None
    size_max: int | None = None
    member_count: int | None = None
    linkedin_members: int | None = None
    hq: str | None = None
    website: str | None = None
    jobs_last_30_days: int | None = None
    last_job_seen_at: str | None = None
    open_jobs: int | None = None


class CompanyListResponse(BaseModel):
    total: int
    page: int
    limit: int
    data: list[CompanyItem]


class WatchlistIn(BaseModel):
    name: str
    keywords: str
    location: str = "Worldwide"
    geo_id: str | None = None
    filters: dict[str, Any] = Field(default_factory=dict)
    active: bool = True


class WatchlistOut(BaseModel):
    id: int
    name: str
    keywords: str
    location: str | None = None
    geo_id: str | None = None
    filters: dict[str, Any] = Field(default_factory=dict)
    active: bool = True
    created_at: str | None = None
    last_run_at: str | None = None


class LeadIn(BaseModel):
    job_id: int | None = None
    type: str | None = "job"
    id: int | str | None = None
    list: str | None = None
    list_id: int | None = None
    list_name: str | None = None
    note: str | None = None
    title: str | None = None
    subtitle: str | None = None
    url: str | None = None
    data: dict[str, Any] | None = None


class LeadListIn(BaseModel):
    name: str


class InvitationIn(BaseModel):
    person_id: str | int | None = None
    public_id: str | int | None = None
    id: str | int | None = None
    message: str | None = None


class MessageIn(BaseModel):
    person_id: str | int | None = None
    public_id: str | int | None = None
    recipient_id: str | int | None = None
    recipient: str | int | None = None
    conversation_id: str | int | None = None
    message: str | None = None
    text: str | None = None
    body_text: str | None = Field(default=None, alias="body")


class ReactionIn(BaseModel):
    type: str | None = None
    reaction: str | None = None


class CommentIn(BaseModel):
    comment: str | None = None
    text: str | None = None
    body_text: str | None = Field(default=None, alias="body")


class AIRequest(BaseModel):
    records: list[dict[str, Any]] = Field(default_factory=list)
    instruction: str | None = None
    criteria: str | None = None
    instructions: str | None = None
    categories: list[str] | None = None
    fields: list[Any] | None = None


class WebhookIn(BaseModel):
    url: str
    events: list[str] | str | None = None
    description: str | None = None


class WebhookRotateSecretIn(BaseModel):
    secret: str | None = None
    overlap_seconds: int | None = Field(default=None, ge=0)


class KeyCreateIn(BaseModel):
    name: str = "key"
    credits: int | None = Field(default=None, ge=0)
    scopes: list[str] | str | None = None
    rate_limit_per_minute: int | None = Field(default=None, ge=0)
    daily_credit_limit: int | None = Field(default=None, ge=0)
    monthly_credit_limit: int | None = Field(default=None, ge=0)
    expires_at: str | None = None
    audience: str | None = None


class RetentionRunIn(BaseModel):
    actor: str | None = None


class DeletionIn(BaseModel):
    date_from: str | None = Field(
        default=None, validation_alias=AliasChoices("date_from", "from", "start")
    )
    date_to: str | None = Field(
        default=None, validation_alias=AliasChoices("date_to", "to", "end")
    )
    actor: str | None = None


class APIErrorBody(BaseModel):
    code: str
    message: str


class APIError(BaseModel):
    error: APIErrorBody
