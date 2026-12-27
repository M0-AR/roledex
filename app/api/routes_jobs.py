from fastapi import APIRouter, Depends, Query

from app.api.deps import require_scope
from app.service.keys import SCOPE_JOBS_READ

from app.models import JobDetail, JobListResponse
from app.service import job_events as job_events_service
from app.service import jobs as jobs_service
from app.service.errors import NotFoundError

router = APIRouter(prefix="/v1", tags=["jobs"], dependencies=[Depends(require_scope(SCOPE_JOBS_READ))])


@router.get("/jobs", response_model=JobListResponse, operation_id="search_jobs")
def list_jobs(
    q: str | None = None,
    company: str | None = None,
    country: list[str] | None = Query(None),
    seniority: list[str] | None = Query(None),
    employment: list[str] | None = Query(None),
    workplace: str | None = None,
    posted: str | None = None,
    salary: bool = False,
    skills: str | None = None,
    sort: str = Query("relevance"),
    limit: int = Query(25, ge=1, le=50),
    offset: int = 0,
    page: int | None = Query(None, ge=1),
    include_closed: bool = False,
):
    return jobs_service.search_jobs(
        q=q,
        company=company,
        country=country,
        seniority=seniority,
        employment=employment,
        workplace=workplace,
        posted=posted,
        salary=salary,
        skills=skills,
        sort=sort,
        limit=limit,
        offset=offset,
        page=page,
        include_closed=include_closed,
    )


@router.get("/jobs/{job_id}", response_model=JobDetail, operation_id="get_job")
def get_job(job_id: int):
    job = jobs_service.get_job(job_id)
    if job is None:
        raise NotFoundError("job_not_found", f"job {job_id} not found")
    return job


@router.get("/jobs/{job_id}/events", operation_id="list_job_events")
def list_job_events(
    job_id: int,
    limit: int = Query(50, ge=1, le=200),
    offset: int = 0,
):
    if jobs_service.get_job(job_id) is None:
        raise NotFoundError("job_not_found", f"job {job_id} not found")
    return job_events_service.list_job_events(job_id, limit=limit, offset=offset)


@router.get("/changes", operation_id="list_changes")
def list_changes(
    since: str | None = None,
    event: str | None = None,
    cursor: int | None = Query(None, ge=0),
    job_id: int | None = Query(None, ge=1),
    category: str | None = None,
    company: str | None = None,
    limit: int = Query(50, ge=1, le=200),
    offset: int = 0,
):
    return job_events_service.list_changes(
        since=since,
        event=event,
        limit=limit,
        offset=offset,
        cursor=cursor,
        job_id=job_id,
        category=category,
        company=company,
    )
