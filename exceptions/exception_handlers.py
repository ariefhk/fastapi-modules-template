"""Central exception → response envelope wiring.

Registers handlers on the FastAPI app so that every error path produces the
same shape (the error envelope defined in ``commons.responses``):

  1. ``AppError`` — domain errors thrown by services. Reads ``code``,
     ``status_code``, ``message``, ``details`` off the instance.
  2. ``RateLimitExceeded`` — slowapi rate-limit trips. Becomes 429 with
     ``code=RATE_LIMIT_EXCEEDED`` and the limit description in details.
  3. ``RequestValidationError`` — pydantic-driven 422s from FastAPI's body
     parsing. The ``exc.errors()`` list goes into ``details``.
  4. ``HTTPException`` — anything raised explicitly via FastAPI/Starlette,
     including 404s for unknown routes and 405s for wrong methods.
  5. ``Exception`` — final catch-all → 500 with no leaked details. The
     full traceback is logged at ERROR so operators can still investigate.

Call ``init_exception_handlers(app)`` from ``main.create_app()``.
"""

import logging

from fastapi import FastAPI, Request
from fastapi.exceptions import RequestValidationError
from slowapi.errors import RateLimitExceeded
from starlette.exceptions import HTTPException as StarletteHTTPException

from commons.responses import APIResponse
from exceptions.exception import AppError

logger = logging.getLogger(__name__)


def init_exception_handlers(app: FastAPI) -> None:
    @app.exception_handler(AppError)
    async def _handle_app_error(request: Request, exc: AppError):
        return APIResponse.error(
            request,
            message=exc.message,
            code=exc.code,
            details=exc.details,
            status_code=exc.status_code,
        )

    @app.exception_handler(RateLimitExceeded)
    async def _handle_rate_limit(request: Request, exc: RateLimitExceeded):
        # exc.detail is a string like "5 per 1 minute" describing the
        # tripped limit. We surface it in details so a client can see WHICH
        # limit they hit when multiple are layered on the same endpoint.
        return APIResponse.error(
            request,
            message="Rate limit exceeded",
            code="RATE_LIMIT_EXCEEDED",
            details=[{"limit": str(exc.detail)}],
            status_code=429,
        )

    @app.exception_handler(RequestValidationError)
    async def _handle_validation_error(request: Request, exc: RequestValidationError):
        # exc.errors() returns the list of pydantic validation issues
        # ([{"type": "missing", "loc": [...], "msg": "...", ...}, ...]).
        return APIResponse.error(
            request,
            message="Validation failed",
            code="VALIDATION_ERROR",
            details=list(exc.errors()),
            status_code=422,
        )

    @app.exception_handler(StarletteHTTPException)
    async def _handle_http_exception(request: Request, exc: StarletteHTTPException):
        return APIResponse.error(
            request,
            message=str(exc.detail),
            code=f"HTTP_{exc.status_code}",
            details=[],
            status_code=exc.status_code,
        )

    @app.exception_handler(Exception)
    async def _handle_uncaught(request: Request, exc: Exception):
        # Log the full traceback so operators can investigate. The response
        # body intentionally hides the message — never echo internal
        # exception strings to the client (may leak SQL fragments, paths,
        # or secrets).
        logger.exception(
            "unhandled exception on %s %s", request.method, request.url.path
        )
        return APIResponse.error(
            request,
            message="Internal server error",
            code="INTERNAL_ERROR",
            details=[],
            status_code=500,
        )
