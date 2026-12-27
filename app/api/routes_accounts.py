from fastapi import APIRouter, Depends, Query, Request

from app.api.deps import effective_key, require_scope
from app.models import CommentIn, InvitationIn, MessageIn, ReactionIn
from app.service import accounts as accounts_service
from app.service.errors import ServiceError

router = APIRouter(prefix="/v1", tags=["accounts"], dependencies=[Depends(require_scope("account:write"))])


@router.get("/accounts", operation_id="list_accounts")
def list_accounts(request: Request):
    return {"data": accounts_service.list_accounts(effective_key(request))}


@router.get("/accounts/{account_id}/me", operation_id="get_my_profile")
def get_my_profile(account_id: str, request: Request):
    return accounts_service.get_my_profile(effective_key(request), account_id=account_id)


@router.get("/people", operation_id="search_people")
def search_people(
    request: Request,
    q: str | None = None,
    page: int = Query(1, ge=1),
    limit: int = Query(10, ge=1, le=50),
    account_id: str | None = None,
):
    return accounts_service.search_people(
        effective_key(request), q=q, page=page, limit=limit, account_id=account_id
    )


@router.get("/people/{public_id}/posts", operation_id="get_person_posts")
def get_person_posts(
    public_id: str,
    request: Request,
    page: int = Query(1, ge=1),
    limit: int = Query(10, ge=1, le=50),
    account_id: str | None = None,
):
    return accounts_service.get_person_posts(
        effective_key(request), public_id, page=page, limit=limit, account_id=account_id
    )


@router.get("/people/{public_id}", operation_id="get_person")
def get_person(
    public_id: str,
    request: Request,
    account_id: str | None = None,
):
    return accounts_service.get_person(
        effective_key(request), public_id, account_id=account_id
    )


@router.get("/linkedin/companies", operation_id="search_linkedin_companies")
def search_linkedin_companies(
    request: Request,
    q: str | None = None,
    page: int = Query(1, ge=1),
    limit: int = Query(10, ge=1, le=50),
    account_id: str | None = None,
):
    return accounts_service.search_linkedin_companies(
        effective_key(request), q=q, page=page, limit=limit, account_id=account_id
    )


@router.get("/companies/{company_id}/employees", operation_id="get_company_employees")
def get_company_employees(
    company_id: str,
    request: Request,
    page: int = Query(1, ge=1),
    limit: int = Query(25, ge=1, le=100),
    account_id: str | None = None,
):
    return accounts_service.get_company_employees(
        effective_key(request), company_id, page=page, limit=limit, account_id=account_id
    )


@router.get("/companies/{company_id}/posts", operation_id="get_company_posts")
def get_company_posts(
    company_id: str,
    request: Request,
    page: int = Query(1, ge=1),
    limit: int = Query(10, ge=1, le=50),
    account_id: str | None = None,
):
    return accounts_service.get_company_posts(
        effective_key(request), company_id, page=page, limit=limit, account_id=account_id
    )


@router.post("/companies/{company_id}/follow", operation_id="follow_company")
def follow_company(
    company_id: str,
    request: Request,
    account_id: str | None = Query(None),
):
    return accounts_service.follow_company(
        effective_key(request), company_id, account_id=account_id
    )


@router.get("/connections", operation_id="list_connections")
def list_connections(
    request: Request,
    page: int = Query(1, ge=1),
    limit: int = Query(25, ge=1, le=100),
    account_id: str | None = None,
):
    return accounts_service.list_connections(
        effective_key(request), page=page, limit=limit, account_id=account_id
    )


@router.get("/invitations", operation_id="list_invitations")
def list_invitations(
    request: Request,
    direction: str | None = None,
    page: int = Query(1, ge=1),
    limit: int = Query(25, ge=1, le=100),
    account_id: str | None = None,
):
    return accounts_service.list_invitations(
        effective_key(request), direction=direction, page=page, limit=limit, account_id=account_id
    )


@router.post("/invitations", operation_id="send_invitation")
def send_invitation(body: InvitationIn, request: Request, account_id: str | None = Query(None)):
    person_id = body.person_id or body.public_id or body.id
    return accounts_service.send_invitation(
        effective_key(request),
        person_id=person_id,
        message=body.message,
        account_id=account_id,
    )


@router.get("/conversations", operation_id="list_conversations")
def list_conversations(
    request: Request,
    page: int = Query(1, ge=1),
    limit: int = Query(25, ge=1, le=100),
    account_id: str | None = None,
):
    return accounts_service.list_conversations(
        effective_key(request), page=page, limit=limit, account_id=account_id
    )


@router.get("/conversations/{conversation_id}", operation_id="get_conversation")
def get_conversation(
    conversation_id: str,
    request: Request,
    account_id: str | None = None,
):
    return accounts_service.get_conversation(
        effective_key(request), conversation_id, account_id=account_id
    )


@router.post("/messages", operation_id="send_message")
def send_message(body: MessageIn, request: Request, account_id: str | None = Query(None)):
    person_id = body.person_id or body.public_id or body.recipient_id or body.recipient
    message = body.message or body.text or body.body_text
    if not message:
        raise ServiceError("validation_error", "message is required", 422)
    return accounts_service.send_message(
        effective_key(request),
        person_id=person_id,
        message=message,
        conversation_id=body.conversation_id,
        account_id=account_id,
    )


@router.get("/posts", operation_id="search_posts")
def search_posts(
    request: Request,
    q: str | None = None,
    posted: str | None = None,
    sort: str = "latest",
    from_id: str | None = Query(None, alias="from"),
    page: int = Query(1, ge=1),
    limit: int = Query(10, ge=1, le=50),
    account_id: str | None = None,
):
    return accounts_service.search_posts(
        effective_key(request),
        q=q,
        posted=posted,
        sort=sort,
        from_person_id=from_id,
        page=page,
        limit=limit,
        account_id=account_id,
    )


@router.get("/posts/{post_id}/reactions", operation_id="get_post_reactions")
def get_post_reactions(
    post_id: str,
    request: Request,
    account_id: str | None = None,
):
    return accounts_service.get_post_reactions(
        effective_key(request), post_id, account_id=account_id
    )


@router.post("/posts/{post_id}/reactions", operation_id="react_to_post")
def react_to_post(
    post_id: str,
    body: ReactionIn,
    request: Request,
    account_id: str | None = Query(None),
):
    return accounts_service.react_to_post(
        effective_key(request),
        post_id,
        reaction=body.reaction or body.type or "like",
        account_id=account_id,
    )


@router.post("/posts/{post_id}/comments", operation_id="comment_on_post")
def comment_on_post(
    post_id: str,
    body: CommentIn,
    request: Request,
    account_id: str | None = Query(None),
):
    text = body.comment or body.text or body.body_text
    if not text:
        raise ServiceError("validation_error", "comment is required", 422)
    return accounts_service.comment_on_post(
        effective_key(request), post_id, text, account_id=account_id
    )


@router.get("/posts/{post_id}", operation_id="get_post")
def get_post(post_id: str, request: Request):
    return accounts_service.get_post(effective_key(request), post_id)


@router.post("/jobs/{job_id}/save", operation_id="save_job")
def save_job(
    job_id: str,
    request: Request,
    account_id: str | None = Query(None),
):
    return accounts_service.save_job(
        effective_key(request), job_id, account_id=account_id
    )
