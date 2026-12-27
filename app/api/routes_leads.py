from fastapi import APIRouter, Depends, Query

from app.api.deps import require_scope
from app.service.keys import SCOPE_JOBS_READ

from app.models import LeadIn, LeadListIn
from app.service import leads as leads_service

router = APIRouter(prefix="/v1", tags=["leads"], dependencies=[Depends(require_scope(SCOPE_JOBS_READ))])


@router.get("/lead-lists", operation_id="list_lead_lists")
def list_lead_lists():
    return {"data": leads_service.list_lead_lists()}


@router.post("/lead-lists", status_code=201, operation_id="create_lead_list")
def create_lead_list(body: LeadListIn):
    return leads_service.create_lead_list(body.name)


@router.get("/leads", operation_id="list_leads")
def list_leads(
    list_id: int | None = None,
    list_name: str | None = None,
    type: str | None = None,
    list: str | None = None,
    limit: int = Query(50, ge=1, le=200),
    offset: int = 0,
):
    return leads_service.list_leads(
        list_id=list_id,
        list_name=list_name or list,
        limit=limit,
        offset=offset,
        lead_type=type,
    )


@router.post("/leads", status_code=201, operation_id="save_lead")
def save_lead(body: LeadIn):
    target = body.id if body.id is not None else body.job_id
    return leads_service.save_lead(
        job_id=body.job_id,
        list_id=body.list_id,
        list_name=body.list_name or body.list,
        note=body.note,
        lead_type=body.type,
        target_id=target,
        title=body.title,
        subtitle=body.subtitle,
        url=body.url,
        data=body.data,
    )
