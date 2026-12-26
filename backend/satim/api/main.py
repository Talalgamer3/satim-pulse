"""FastAPI application factory with CORS, request IDs, and RFC 7807 error handling."""

from __future__ import annotations

import uuid
from collections.abc import Awaitable, Callable

from fastapi import FastAPI, Request, Response
from fastapi.exceptions import RequestValidationError
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse
from starlette.exceptions import HTTPException as StarletteHTTPException

from satim.api.deps import get_repository
from satim.api.routes_ask import router as ask_router
from satim.api.routes_merchants import router as merchants_router
from satim.api.routes_ops import router as ops_router
from satim.api.routes_overview import router as overview_router
from satim.api.routes_triage import router as triage_router
from satim.pipeline.privacy import contains_pan
from satim.storage.repository import ArtifactRepository
from satim.wording import WordingViolation, find_forbidden

ALLOWED_ORIGINS: tuple[str, ...] = (
    "http://localhost:5173",
    "http://127.0.0.1:5173",
    "http://localhost:3000",
)


def _problem_response(
    request: Request,
    status_code: int,
    title: str,
    detail: str,
) -> JSONResponse:
    request_id = getattr(request.state, "request_id", uuid.uuid4().hex)
    return JSONResponse(
        status_code=status_code,
        media_type="application/problem+json",
        headers={"X-Request-ID": request_id},
        content={
            "type": "about:blank",
            "title": title,
            "status": status_code,
            "detail": detail,
            "instance": str(request.url.path),
            "request_id": request_id,
        },
    )


def create_app(repository: ArtifactRepository | None = None) -> FastAPI:
    """Create and configure the SATIM Payment Anomaly Intelligence FastAPI app."""
    application = FastAPI(
        title="SATIM Payment Anomaly Intelligence API",
        version="1.0.0",
        description="Operational payment monitoring, triage, forecasting, and model reporting API.",
    )

    application.add_middleware(
        CORSMiddleware,
        allow_origins=list(ALLOWED_ORIGINS),
        allow_credentials=True,
        allow_methods=["GET", "POST", "PUT", "PATCH", "DELETE", "OPTIONS"],
        allow_headers=["*"],
    )

    @application.middleware("http")
    async def attach_request_id(
        request: Request,
        call_next: Callable[[Request], Awaitable[Response]],
    ) -> Response:
        req_id = request.headers.get("X-Request-ID") or uuid.uuid4().hex
        request.state.request_id = req_id
        response = await call_next(request)
        response.headers["X-Request-ID"] = req_id
        return response

    @application.exception_handler(StarletteHTTPException)
    async def handle_http_exception(
        request: Request,
        exc: StarletteHTTPException,
    ) -> JSONResponse:
        return _problem_response(request, exc.status_code, "Request error", str(exc.detail))

    @application.exception_handler(KeyError)
    async def handle_key_error(request: Request, exc: KeyError) -> JSONResponse:
        return _problem_response(request, 404, "Resource not found", str(exc).strip("'\""))

    @application.exception_handler(RequestValidationError)
    async def handle_request_validation(
        request: Request,
        exc: RequestValidationError,
    ) -> JSONResponse:
        fields = sorted(
            {".".join(str(part) for part in err.get("loc", [])) for err in exc.errors()}
        )
        detail = (
            f"Invalid request parameter(s): {', '.join(fields)}"
            if fields
            else "Invalid input."
        )
        return _problem_response(request, 422, "Validation error", detail)

    @application.exception_handler(WordingViolation)
    async def handle_wording_violation(request: Request, exc: WordingViolation) -> JSONResponse:
        del exc  # never echo disallowed wording back in HTTP responses
        return _problem_response(
            request,
            422,
            "Operational wording policy violation",
            "Input contains disallowed non-operational terminology; use operational wording.",
        )

    @application.exception_handler(ValueError)
    async def handle_value_error(request: Request, exc: ValueError) -> JSONResponse:
        raw_detail = str(exc)
        safe_detail = (
            "Invalid operational input."
            if contains_pan(raw_detail) or find_forbidden(raw_detail)
            else raw_detail
        )
        return _problem_response(request, 422, "Validation error", safe_detail)

    @application.exception_handler(Exception)
    async def handle_unexpected_error(request: Request, exc: Exception) -> JSONResponse:
        del exc  # never expose stack traces or raw internals in HTTP responses
        return _problem_response(request, 500, "Internal server error", "Unexpected server error.")

    if repository is not None:
        application.dependency_overrides[get_repository] = lambda: repository

    application.include_router(overview_router)
    application.include_router(merchants_router)
    application.include_router(triage_router)
    application.include_router(ops_router)
    application.include_router(ask_router)
    return application


app = create_app()
