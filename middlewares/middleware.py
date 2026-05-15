import logging

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware
from slowapi.middleware import SlowAPIMiddleware

from commons.config import Configs
from commons.rate_limit import limiter
from loggers.request_id import RequestIDMiddleware
from loggers.request_logging import RequestLoggingMiddleware
from modules.idempotency.middleware import IdempotencyMiddleware

logger = logging.getLogger(__name__)


def init_middlewares(app: FastAPI, configs: Configs) -> None:
    """Register all middleware on the FastAPI app.

    Middleware ordering matters — Starlette runs them OUTERMOST FIRST, which
    means the LAST one added here runs FIRST per request. RequestIDMiddleware
    must be outermost so the request_id contextvar is set before anything else
    logs, so it is added last.
    """
    # CORS — origins are read from settings (comma-separated in .env files).
    # An empty list disables cross-origin requests entirely.
    app.add_middleware(
        CORSMiddleware,
        allow_origins=configs.CORS_ALLOW_ORIGINS,
        allow_credentials=configs.CORS_ALLOW_CREDENTIALS,
        allow_methods=configs.CORS_ALLOW_METHODS,
        allow_headers=configs.CORS_ALLOW_HEADERS,
    )

    # Pretty-printed request/response logging with redaction. The "what
    # gets logged" knobs:
    #   LOG_REQUESTS          on/off master switch for the whole middleware
    #   LOG_REQUEST_BODY      include the request body in the pretty entry
    #   LOG_RESPONSE_BODY     include the response body in the pretty entry
    #   LOG_MAX_BODY_BYTES    bodies bigger than this are summarised, not echoed
    #   LOG_MAX_LIST_ITEMS    per-list display cap inside the pretty JSON
    #   LOG_MAX_STRING_LENGTH per-string display cap
    if configs.LOG_REQUESTS:
        skip_paths = tuple(configs.LOG_SKIP_PATHS)
        app.add_middleware(
            RequestLoggingMiddleware,
            log_request_body=configs.LOG_REQUEST_BODY,
            log_response_body=configs.LOG_RESPONSE_BODY,
            max_body_bytes=configs.LOG_MAX_BODY_BYTES,
            max_list_items=configs.LOG_MAX_LIST_ITEMS,
            max_string_length=configs.LOG_MAX_STRING_LENGTH,
            skip_paths=skip_paths,
        )

        if len(skip_paths) == 0:
            skip_summary = "none"
        else:
            skip_summary = ",".join(skip_paths)

        logger.info(
            "request logging: ENABLED "
            "(req_body=%s, resp_body=%s, max_body_bytes=%d, skip_paths=%s)",
            configs.LOG_REQUEST_BODY,
            configs.LOG_RESPONSE_BODY,
            configs.LOG_MAX_BODY_BYTES,
            skip_summary,
        )
    else:
        logger.info(
            "request logging: DISABLED — set LOG_REQUESTS=true in "
            ".env.%s to enable verbose request/response log entries",
            configs.ENVIRONMENT,
        )

    # Rate limiting (slowapi). The limiter must be reachable from request
    # handlers via ``request.app.state.limiter``; SlowAPIMiddleware provides
    # the request_filter hook that drives default_limits enforcement.
    app.state.limiter = limiter

    app.add_middleware(SlowAPIMiddleware)

    # Idempotency-Key handling for POST/PUT/PATCH/DELETE. No-op for any
    # request that doesn't supply the header. Sits INSIDE RequestIDMiddleware
    # so cache-hit / cache-miss / 409 log lines all carry the right request_id.
    app.add_middleware(IdempotencyMiddleware)

    # OUTERMOST (added LAST) — so every other middleware/handler sees the
    # request_id contextvar already set, and the response carries the
    # X-Request-Id header back to the client.
    app.add_middleware(RequestIDMiddleware)
