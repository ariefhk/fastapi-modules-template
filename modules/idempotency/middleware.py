"""Idempotency-Key HTTP middleware.

Standard pattern from the Idempotency-Key IETF draft:

  1. Client supplies ``Idempotency-Key: <unique-id>`` (UUIDv4 conventional)
     on a mutating request (POST/PUT/PATCH/DELETE).
  2. Server hashes (method, path, query, body) and looks up the key.
     a. Not found            → process the request, capture the response,
                               store (key → response, TTL).
     b. Found, hash matches  → REPLAY the cached response verbatim.
     c. Found, hash differs  → 409 IDEMPOTENCY_KEY_CONFLICT (the client
                               reused the key for a different operation).
  3. GET/HEAD/OPTIONS are skipped — already idempotent by HTTP semantics.
  4. Requests without the header are skipped — opt-in per request.

Why a middleware (not a dependency):
  * The middleware can SHORT-CIRCUIT before the route handler runs (cache
    hit) and CAPTURE the response body after the handler runs (cache miss).
    A FastAPI dependency can do the first but not the second.

Body handling (the subtle part):

  * Starlette consumes the request body once (it's an async iterator over
    chunks). We need to read it twice — once for hashing, once for the
    handler — so we cache the bytes and rebuild ``request._receive``.

  * Likewise the response body is a streaming iterator. We drain it,
    cache the bytes, and rebuild a ``Response`` with the same content
    so FastAPI's downstream send works as usual.

DB session handling:

  * Uses ``open_background_db_session()`` from ``databases/session.py`` for both the lookup
    (read-only) and the store (write). Each is its own short-lived
    transaction — middleware can't reuse the route handler's session
    because that session is created/torn down by ``get_request_db`` inside the
    request lifecycle, and the middleware sits OUTSIDE that.

  * If the DB is unreachable during lookup we DO NOT fail the request —
    we log and pass through to the handler. Idempotency is best-effort
    correctness, not a hard gate. (Set ``IDEMPOTENCY_FAIL_OPEN=false``
    in settings to flip this to "503 the request" if your domain
    requires hard guarantees.)
"""

import json
import logging
from collections.abc import Awaitable, Callable

from commons.config import get_configs
from commons.responses import APIResponse
from databases.session import open_background_db_session
from modules.idempotency.exception import IdempotencyKeyConflictError
from modules.idempotency.repository import IdempotencyRepository
from modules.idempotency.service import IdempotencyService, compute_request_hash
from starlette.middleware.base import BaseHTTPMiddleware
from starlette.requests import Request
from starlette.responses import Response

logger = logging.getLogger(__name__)


# Header name from the IETF draft: https://datatracker.ietf.org/doc/draft-ietf-httpapi-idempotency-key-header/
IDEMPOTENCY_HEADER = "Idempotency-Key"

# Methods we apply idempotency to. GET/HEAD/OPTIONS are already idempotent
# by HTTP semantics; intercepting them adds latency for no value.
_MUTATING_METHODS = frozenset({"POST", "PUT", "PATCH", "DELETE"})

# Headers we DO replay from a cached response. Set-Cookie etc. are not
# idempotent in the colloquial sense (they may carry per-session state)
# so we drop them. Content-Type is the only one most JSON APIs need.
_REPLAYABLE_HEADERS = frozenset({"content-type"})


class IdempotencyMiddleware(BaseHTTPMiddleware):
    """See module docstring for the full flow."""

    async def dispatch(
        self,
        request: Request,
        call_next: Callable[[Request], Awaitable[Response]],
    ) -> Response:
        # Fast path: skip every request that doesn't opt in.
        if request.method not in _MUTATING_METHODS:
            return await call_next(request)

        key = request.headers.get(IDEMPOTENCY_HEADER, "")
        if key == "":
            return await call_next(request)

        # Read the body ONCE, cache the bytes, then rebuild request._receive
        # so the route handler can also consume it. Without this, the
        # downstream handler would see an empty body.
        body_bytes = await request.body()

        async def _replay_receive() -> dict[str, object]:
            return {"type": "http.request", "body": body_bytes, "more_body": False}

        request._receive = _replay_receive  # type: ignore[assignment]

        request_hash = compute_request_hash(
            method=request.method,
            path=request.url.path,
            query_string=request.url.query,
            body=body_bytes,
        )

        configs = get_configs()
        ttl_hours = configs.IDEMPOTENCY_TTL_HOURS
        fail_open = configs.IDEMPOTENCY_FAIL_OPEN

        # --- Step 1: lookup ------------------------------------------------
        # NB: this middleware sits OUTSIDE FastAPI's exception_handler chain
        # (custom Starlette middlewares wrap the handler-mounted middlewares,
        # not the other way around). So when the lookup raises a domain
        # error, we render the envelope HERE rather than re-raising into a
        # void — re-raising would propagate past the @app.exception_handler
        # decorators and surface as an unhandled 500 (or worse, kill the
        # connection in production).
        cached: object | None = None
        try:
            async with open_background_db_session() as session:
                repo = IdempotencyRepository(session)
                service = IdempotencyService(repository=repo, ttl_hours=ttl_hours)
                cached = await service.lookup(key=key, request_hash=request_hash)
        except IdempotencyKeyConflictError as conflict_err:
            envelope = APIResponse.error(
                request,
                message=conflict_err.message,
                code=conflict_err.code,
                details=conflict_err.details,
                status_code=conflict_err.status_code,
            )
            return envelope
        except Exception:
            logger.exception(
                "idempotency lookup failed; falling back to fail_open=%s", fail_open
            )
            if not fail_open:
                envelope = APIResponse.error(
                    request,
                    message="Idempotency store unavailable",
                    code="IDEMPOTENCY_STORE_UNAVAILABLE",
                    details=[],
                    status_code=503,
                )
                return envelope
            # fail-open: treat as a cache miss and let the handler run.
            cached = None

        if cached is not None:
            return _replay(cached)

        # --- Step 2: forward to handler -----------------------------------
        response = await call_next(request)

        # Only cache 2xx/4xx (not 5xx) so transient server errors aren't
        # cached and replayed. 4xx IS cached — clients should see the same
        # validation error for an identical retry, not a fresh 422 dance.
        if response.status_code >= 500:
            return response

        # --- Step 3: capture response body -------------------------------
        # ``call_next`` returns a Starlette _StreamingResponse at runtime,
        # which always has ``body_iterator``. The static return type is
        # the more general ``Response``, which doesn't expose it — pull
        # the attribute via getattr so mypy doesn't trip on the lookup.
        body_iterator = getattr(response, "body_iterator", None)
        if body_iterator is None:
            response_body = b""
        else:
            body_chunks: list[bytes] = []
            async for chunk in body_iterator:
                if isinstance(chunk, str):
                    body_chunks.append(chunk.encode("utf-8"))
                else:
                    body_chunks.append(chunk)
            response_body = b"".join(body_chunks)

        # Filter the headers we'll replay. Lower-case keys for stable
        # serialisation in JSONB.
        replay_headers: dict[str, str] = {}
        for header_key, header_value in response.headers.items():
            lower = header_key.lower()
            if lower in _REPLAYABLE_HEADERS:
                replay_headers[lower] = header_value

        # --- Step 4: store cache ------------------------------------------
        try:
            async with open_background_db_session() as session:
                repo = IdempotencyRepository(session)
                service = IdempotencyService(repository=repo, ttl_hours=ttl_hours)
                await service.record(
                    key=key,
                    request_hash=request_hash,
                    response_status=response.status_code,
                    response_headers=replay_headers,
                    response_body=response_body,
                )
        except Exception:
            # Best-effort store: a DB hiccup here shouldn't break a
            # successful response. Log and move on.
            logger.exception("idempotency record failed for key=%s", key)

        # Rebuild the response so the body iterator we just consumed is
        # replaced — otherwise the downstream send would see an empty body.
        rebuilt = Response(
            content=response_body,
            status_code=response.status_code,
            headers=dict(response.headers),
            media_type=response.media_type,
        )
        return rebuilt


def _replay(cached_row: object) -> Response:
    """Rebuild a Response from a cached IdempotencyKey row."""
    # Local import to avoid a top-level cycle (models → Base → ...).
    from modules.idempotency.model import IdempotencyKey  # noqa: PLC0415

    if not isinstance(cached_row, IdempotencyKey):
        # Should be unreachable — service.lookup only returns this type
        # or None. Defensive check so a future refactor that breaks the
        # contract fails loudly here, not in the response chain.
        raise TypeError(
            "IdempotencyMiddleware._replay expected IdempotencyKey, got "
            f"{type(cached_row).__name__}"
        )

    # Surface the cache hit to the client so they can tell whether their
    # retry was deduplicated or freshly processed.
    headers: dict[str, str] = {"X-Idempotent-Replay": "true"}
    for header_key, header_value in cached_row.response_headers.items():
        # response_headers is JSONB; values are guaranteed strings by
        # the storage path in IdempotencyMiddleware.dispatch.
        if isinstance(header_value, str):
            headers[header_key] = header_value
        else:
            headers[header_key] = json.dumps(header_value)

    return Response(
        content=cached_row.response_body,
        status_code=cached_row.response_status,
        headers=headers,
    )
