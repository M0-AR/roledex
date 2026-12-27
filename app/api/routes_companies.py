from fastapi import APIRouter, Depends, Query

from app.api.deps import require_scope
from app.service.keys import SCOPE_JOBS_READ

from app.models import CompanyListResponse
from app.service import companies as companies_service
from app.service.errors import NotFoundError

router = APIRouter(prefix="/v1", tags=["companies"], dependencies=[Depends(require_scope(SCOPE_JOBS_READ))])


@router.get("/companies", response_model=CompanyListResponse, operation_id="search_companies")
def list_companies(
    q: str | None = None,
    industry: str | None = None,
    country: list[str] | None = Query(None),
    size: int | None = Query(None, ge=1),
    hiring: bool = False,
    profiled: bool = False,
    limit: int = Query(25, ge=1, le=50),
    offset: int = 0,
    page: int | None = Query(None, ge=1),
):
    return companies_service.search_companies(
        q=q,
        industry=industry,
        country=country,
        size=size,
        hiring=hiring,
        profiled=profiled,
        limit=limit,
        offset=offset,
        page=page,
    )


@router.get("/companies/{company_id}", operation_id="get_company")
def get_company(company_id: str):
    result = companies_service.get_company(company_id)
    if result is None:
        raise NotFoundError("company_not_found", f"company {company_id} not found")
    return result
