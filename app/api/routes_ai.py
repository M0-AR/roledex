from fastapi import APIRouter, Depends, Request, Response

from app.api.deps import charge_dynamic, effective_key, require_scope
from app.config import settings
from app.models import AIRequest
from app.service import ai as ai_service
from app.service import credits

router = APIRouter(prefix="/v1/ai", tags=["ai"], dependencies=[Depends(require_scope("jobs:read"))])


def _precheck(request: Request, records: list[dict]) -> None:
    if settings.credits_enabled and records and len(records) <= ai_service.MAX_RECORDS:
        credits.ensure_credits(effective_key(request), len(records))


def _charge(request: Request, response: Response, op: str, records: list[dict]) -> None:
    if settings.credits_enabled and records and len(records) <= ai_service.MAX_RECORDS:
        charge_dynamic(request, response, op, len(records))


@router.post("/score", operation_id="ai_score")
def score(body: AIRequest, request: Request, response: Response):
    _precheck(request, body.records)
    result = ai_service.ai_score(
        body.records, body.instruction, criteria=body.criteria or body.instructions
    )
    _charge(request, response, "ai_score", body.records)
    return result


@router.post("/classify", operation_id="ai_classify")
def classify(body: AIRequest, request: Request, response: Response):
    _precheck(request, body.records)
    result = ai_service.ai_classify(
        body.records, body.instruction, categories=body.categories
    )
    _charge(request, response, "ai_classify", body.records)
    return result


@router.post("/extract", operation_id="ai_extract")
def extract(body: AIRequest, request: Request, response: Response):
    _precheck(request, body.records)
    result = ai_service.ai_extract(
        body.records, body.instruction, fields=body.fields
    )
    _charge(request, response, "ai_extract", body.records)
    return result


@router.post("/write", operation_id="ai_write")
def write(body: AIRequest, request: Request, response: Response):
    _precheck(request, body.records)
    result = ai_service.ai_write(
        body.records, body.instruction, criteria=body.criteria or body.instructions
    )
    _charge(request, response, "ai_write", body.records)
    return result
