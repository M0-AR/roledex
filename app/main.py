import json
from contextlib import asynccontextmanager
from pathlib import Path

from fastapi import Depends, FastAPI, Request
from fastapi.encoders import jsonable_encoder
from fastapi.exceptions import RequestValidationError
from fastapi.responses import FileResponse, JSONResponse
from fastapi.staticfiles import StaticFiles
from starlette.exceptions import HTTPException as StarletteHTTPException

from app.api import routes_accounts, routes_admin, routes_ai, routes_companies, routes_jobs, routes_leads
from app.api.deps import charge_credits, require_auth
from app.config import settings
from app.db import init_db
from app.mcp_server import MCPAuthGuard, build_mcp
from app.scheduler import start_scheduler, stop_scheduler
from app.service import credits
from app.service.errors import ServiceError

UI_DIR = Path(__file__).resolve().parent / "ui"


class NoCacheStaticFiles(StaticFiles):
    async def get_response(self, path, scope):
        response = await super().get_response(path, scope)
        response.headers["Cache-Control"] = "no-cache"
        return response


class McpPathCompat:
    def __init__(self, app):
        self.app = app

    async def __call__(self, scope, receive, send):
        if scope["type"] == "http" and scope.get("path") == "/mcp":
            scope = dict(scope)
            scope["path"] = "/mcp/"
            if scope.get("raw_path") in (None, b"/mcp"):
                scope["raw_path"] = b"/mcp/"
        await self.app(scope, receive, send)


def create_app() -> FastAPI:
    mcp_app = build_mcp().http_app(path="/", stateless_http=True)

    @asynccontextmanager
    async def lifespan(app: FastAPI):
        init_db()
        async with mcp_app.lifespan(app):
            start_scheduler()
            try:
                yield
            finally:
                stop_scheduler()

    app = FastAPI(title=settings.app_name, version="0.2.0", lifespan=lifespan)

    def refund_failed_charge(request: Request) -> dict[str, str]:
        info = getattr(request.state, "credit_charge", None)
        if not info:
            return {}
        request.state.credit_charge = None
        remaining = credits.refund(info["key"], info["op"], info["cost"])
        return {"x-credits-remaining": str(remaining)}

    @app.exception_handler(ServiceError)
    async def service_error_handler(request: Request, exc: ServiceError):
        return JSONResponse(
            status_code=exc.status,
            content={"error": {"code": exc.code, "message": exc.message}},
            headers=refund_failed_charge(request),
        )

    @app.exception_handler(RequestValidationError)
    async def validation_error_handler(request: Request, exc: RequestValidationError):
        return JSONResponse(
            status_code=422,
            content={
                "error": {
                    "code": "validation_error",
                    "message": "invalid request",
                    "details": jsonable_encoder(exc.errors()),
                }
            },
            headers=refund_failed_charge(request),
        )

    @app.exception_handler(StarletteHTTPException)
    async def http_error_handler(request: Request, exc: StarletteHTTPException):
        detail = exc.detail
        if isinstance(detail, dict) and "code" in detail:
            body = {"error": detail}
        else:
            body = {"error": {"code": f"http_{exc.status_code}", "message": str(detail)}}
        return JSONResponse(status_code=exc.status_code, content=body)

    app.include_router(routes_admin.public_router)
    for router in (
        routes_jobs.router,
        routes_companies.router,
        routes_leads.router,
        routes_ai.router,
        routes_accounts.router,
        routes_admin.router,
    ):
        app.include_router(router, dependencies=[Depends(require_auth), Depends(charge_credits)])

    @app.get("/", include_in_schema=False)
    def ui_index():
        return FileResponse(UI_DIR / "templates" / "index.html")

    app.mount("/static", NoCacheStaticFiles(directory=UI_DIR / "static"), name="static")
    app.mount("/mcp", MCPAuthGuard(mcp_app))
    app.add_middleware(McpPathCompat)
    return app


app = create_app()
