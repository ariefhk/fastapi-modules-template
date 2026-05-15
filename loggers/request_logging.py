"""HTTP request/response logging middleware with redaction.

For every request, logs a single multi-line entry containing:

  request:
    method, path, query, headers (auth fields redacted), body (sensitive
    fields redacted, parsed as JSON when possible)
  response:
    status_code, headers, body, elapsed_ms

Body parsing only happens for ``application/json`` content. Non-JSON bodies
(file uploads, binary downloads, streaming responses) are summarised by size
so we never log raw bytes.

Redaction
---------
Two category-based redaction sets are applied:

  * REDACT_HEADERS — header *names* (case-insensitive). The value is replaced
    with the literal string "[REDACTED]". Covers auth/session/proxy tokens.
  * REDACT_BODY_FIELDS — body field *names* (case-insensitive, recursive).
    Walks dicts and lists and replaces matching values with "[REDACTED]".

Both lists are module-level constants so they can be extended by importers
(e.g. ``REDACT_BODY_FIELDS.add("ssn")``).

Limits
------
Bodies larger than ``max_body_bytes`` are not logged in full — just a size
marker. The default cap is intentionally low so the log volume stays bounded
even when someone POSTs a large payload by mistake.
"""

import json
import logging
import time
from collections.abc import Mapping
from typing import Any, cast

from starlette.middleware.base import BaseHTTPMiddleware
from starlette.requests import Request
from starlette.responses import Response, StreamingResponse
from starlette.types import ASGIApp

logger = logging.getLogger("api.requests")

REDACTED = "[REDACTED]"

# Header names whose VALUES must be redacted before logging. Match is
# case-insensitive — Starlette lower-cases header names by convention.
REDACT_HEADERS: set[str] = {
    "authorization",
    "proxy-authorization",
    "cookie",
    "set-cookie",
    "x-api-key",
    "x-auth-token",
}

# Body field names (at any nesting depth) whose values must be redacted.
# Match is case-insensitive on the dict key.
REDACT_BODY_FIELDS: set[str] = {
    "password",
    "hashed_password",
    "secret",
    "secret_key",
    "token",
    "access_token",
    "refresh_token",
    "id_token",
    "api_key",
    "apikey",
    "authorization",
    "client_secret",
}


def _redact_value(value: Any) -> Any:
    """Recursively redact sensitive fields inside dicts and lists."""
    if isinstance(value, Mapping):
        redacted_map: dict[Any, Any] = {}
        for key in value.keys():
            inner = value[key]
            if key.lower() in REDACT_BODY_FIELDS:
                redacted_map[key] = REDACTED
            else:
                redacted_map[key] = _redact_value(inner)
        return redacted_map
    if isinstance(value, list):
        redacted_list: list[Any] = []
        for item in value:
            redacted_list.append(_redact_value(item))
        return redacted_list
    return value


def _truncate_for_display(
    value: Any,
    *,
    max_list_items: int,
    max_string_length: int,
) -> Any:
    """Recursively shorten long strings/lists for log readability.

    * Strings longer than ``max_string_length`` are cut to that length and
      suffixed with ``"... (N chars)"`` so the original size is still visible.
    * Lists longer than ``max_list_items`` keep the first N elements and
      append a ``"... +M more items"`` placeholder.
    * Dicts pass through (their keys are domain-specific — truncating them
      would make the log misleading).

    Run AFTER redaction so we don't accidentally truncate something that
    would have been redacted into ``"[REDACTED]"`` anyway.
    """
    if isinstance(value, str):
        if max_string_length > 0 and len(value) > max_string_length:
            head = value[:max_string_length]
            return head + f"... ({len(value)} chars)"
        return value
    if isinstance(value, Mapping):
        truncated_map: dict[Any, Any] = {}
        for key in value.keys():
            inner = value[key]
            truncated_map[key] = _truncate_for_display(
                inner,
                max_list_items=max_list_items,
                max_string_length=max_string_length,
            )
        return truncated_map
    if isinstance(value, list):
        if max_list_items > 0 and len(value) > max_list_items:
            head_list: list[Any] = []
            head_slice = value[:max_list_items]
            for item in head_slice:
                head_list.append(
                    _truncate_for_display(
                        item,
                        max_list_items=max_list_items,
                        max_string_length=max_string_length,
                    )
                )
            remaining = len(value) - max_list_items
            head_list.append(f"... +{remaining} more items")
            return head_list

        truncated_list: list[Any] = []
        for item in value:
            truncated_list.append(
                _truncate_for_display(
                    item,
                    max_list_items=max_list_items,
                    max_string_length=max_string_length,
                )
            )
        return truncated_list
    return value


def _redact_headers(headers: Mapping[str, str]) -> dict[str, str]:
    result: dict[str, str] = {}
    for name in headers.keys():
        value = headers[name]
        if name.lower() in REDACT_HEADERS:
            result[name] = REDACTED
        else:
            result[name] = value
    return result


def _is_json(content_type: str | None) -> bool:
    if not content_type:
        return False
    # Match "application/json", "application/json; charset=utf-8",
    # "application/problem+json", etc.
    main = content_type.split(";", 1)[0].strip().lower()
    return main == "application/json" or main.endswith("+json")


def _decode_json_body(body: bytes) -> Any | str:
    """Return parsed JSON, or a placeholder if the bytes don't decode."""
    if not body:
        return None
    try:
        return json.loads(body)
    except (json.JSONDecodeError, UnicodeDecodeError):
        return f"[non-json body: {len(body)} bytes]"


class RequestLoggingMiddleware(BaseHTTPMiddleware):
    """Log every HTTP request/response as a single pretty-printed JSON entry.

    Skips path prefixes in ``skip_paths`` (default: docs/openapi/health) so
    the log isn't drowned by Swagger or liveness probes.
    """

    def __init__(
        self,
        app: ASGIApp,
        *,
        log_request_body: bool = True,
        log_response_body: bool = True,
        max_body_bytes: int = 10_000,
        max_list_items: int = 5,
        max_string_length: int = 200,
        skip_paths: tuple[str, ...] = (
            "/docs",
            "/redoc",
            "/openapi.json",
            "/health",
        ),
    ) -> None:
        super().__init__(app)
        self.log_request_body = log_request_body
        self.log_response_body = log_response_body
        self.max_body_bytes = max_body_bytes
        # Per-element display caps. 0 disables the cap (full value logged).
        self.max_list_items = max_list_items
        self.max_string_length = max_string_length
        self.skip_paths = skip_paths

    async def dispatch(self, request: Request, call_next):
        should_skip = False
        for prefix in self.skip_paths:
            if request.url.path.startswith(prefix):
                should_skip = True
                break
        if should_skip:
            return await call_next(request)

        start = time.perf_counter()
        request_body_logged = await self._capture_request_body(request)

        response = await call_next(request)

        elapsed_ms = (time.perf_counter() - start) * 1000.0
        response, response_body_logged = await self._capture_response_body(response)

        # Redaction first (security), then display-truncation (readability).
        # The order matters: truncating before redacting could leak the head
        # of a long secret into the log.
        def shape(value: Any) -> Any:
            return _truncate_for_display(
                _redact_value(value),
                max_list_items=self.max_list_items,
                max_string_length=self.max_string_length,
            )

        record: dict[str, Any] = {
            "request": {
                "method": request.method,
                "path": request.url.path,
                "query": dict(request.query_params),
                "headers": _redact_headers(dict(request.headers)),
                "body": shape(request_body_logged),
            },
            "response": {
                "status_code": response.status_code,
                "headers": _redact_headers(dict(response.headers)),
                "body": shape(response_body_logged),
                "elapsed_ms": round(elapsed_ms, 2),
            },
        }

        # The single-line summary is what `grep | awk` users want; the
        # pretty JSON below is for humans tailing the log.
        logger.info(
            "%s %s -> %d (%.2fms)\n%s",
            request.method,
            request.url.path,
            response.status_code,
            elapsed_ms,
            json.dumps(record, indent=2, ensure_ascii=False, default=str),
        )

        return response

    async def _capture_request_body(self, request: Request) -> Any:
        """Read and cache the request body so the route handler can re-read it."""
        if not self.log_request_body:
            return None
        if request.method not in ("POST", "PUT", "PATCH", "DELETE"):
            return None

        body = await request.body()
        if not body:
            return None
        if len(body) > self.max_body_bytes:
            return f"[request body too large: {len(body)} bytes]"
        if not _is_json(request.headers.get("content-type")):
            return f"[non-json request body: {len(body)} bytes]"
        return _decode_json_body(body)

    async def _capture_response_body(self, response: Response) -> tuple[Response, Any]:
        """Drain the response body so we can log it, then return a fresh Response.

        BaseHTTPMiddleware always hands us a StreamingResponse-shaped object
        with ``body_iterator``. We exhaust it, log it, and rebuild a plain
        Response so downstream callers still get the bytes.
        """
        if not self.log_response_body:
            return response, None

        # BaseHTTPMiddleware's contract: ``call_next`` always returns a
        # _StreamingResponse internally (annotated as ``Response`` for the
        # public API). The cast tells the type checker we know the runtime
        # type has body_iterator.
        streaming = cast(StreamingResponse, response)
        body_chunks: list[bytes] = []
        async for chunk in streaming.body_iterator:
            # body_iterator can yield bytes / bytearray / memoryview / str.
            # bytes() handles all the bytes-like cases; str needs encoding.
            if isinstance(chunk, str):
                body_chunks.append(chunk.encode("utf-8"))
            else:
                body_chunks.append(bytes(chunk))
        body_bytes = b"".join(body_chunks)

        new_response = Response(
            content=body_bytes,
            status_code=response.status_code,
            headers=dict(response.headers),
            media_type=response.media_type,
        )

        if not body_bytes:
            return new_response, None
        if len(body_bytes) > self.max_body_bytes:
            return new_response, f"[response body too large: {len(body_bytes)} bytes]"
        if not _is_json(response.headers.get("content-type")):
            return new_response, f"[non-json response body: {len(body_bytes)} bytes]"

        return new_response, _decode_json_body(body_bytes)
