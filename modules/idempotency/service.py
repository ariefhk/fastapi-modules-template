"""Idempotency module — service.

What the middleware needs from this layer:

  * ``compute_request_hash(...)`` — canonical fingerprint for a request.
  * ``lookup(key, request_hash)``  — fetch a cached response IF the
    fingerprint matches; raise ``IdempotencyKeyConflictError`` if it
    doesn't; return ``None`` if there is no row.
  * ``record(...)``                — store a fresh response with TTL.
  * ``cleanup_expired()``          — sweep past-due rows (called from a
    scheduled job or admin script).

Hashing convention (kept here, not in the repo, so the middleware never
ad-hocs its own):

    sha256( method + ":" + path + "?" + query + "\n" + body_bytes )

A retry that keeps method/path/query/body identical → identical hash →
cached response. A retry that changes any of those → different hash →
``IdempotencyKeyConflictError`` (409).
"""

import hashlib
from datetime import timedelta
from typing import Any

from commons.date import now_utc
from modules.idempotency.exception import IdempotencyKeyConflictError
from modules.idempotency.model import IdempotencyKey
from modules.idempotency.repository import IdempotencyRepository


def compute_request_hash(
    *,
    method: str,
    path: str,
    query_string: str,
    body: bytes,
) -> str:
    """Canonical fingerprint for a request. See module docstring for shape."""
    hasher = hashlib.sha256()
    hasher.update(method.upper().encode("ascii"))
    hasher.update(b":")
    hasher.update(path.encode("utf-8"))
    hasher.update(b"?")
    hasher.update(query_string.encode("utf-8"))
    hasher.update(b"\n")
    hasher.update(body)
    return hasher.hexdigest()


class IdempotencyService:
    def __init__(
        self,
        *,
        repository: IdempotencyRepository,
        ttl_hours: int,
    ) -> None:
        self.repository = repository
        self.ttl_hours = ttl_hours

    async def lookup(
        self, *, key: str, request_hash: str
    ) -> IdempotencyKey | None:
        """Return the cached row, or None if the key has never been used.

        Raises ``IdempotencyKeyConflictError`` if the key exists but with
        a different request fingerprint — a client almost-certainly bug
        we surface as 409 rather than silently returning the wrong body.
        """
        row = await self.repository.get(key)
        if row is None:
            return None

        if row.request_hash != request_hash:
            message = (
                "Idempotency-Key was previously used with a different "
                "request body / path / method"
            )
            raise IdempotencyKeyConflictError(message)

        # Past expiry → treat as if it doesn't exist; the caller will
        # process the request fresh and store a new row. We don't delete
        # the stale row here on the read path; the cleanup sweep handles
        # that to keep the read path simple.
        if row.expires_at < now_utc():
            return None

        return row

    async def record(
        self,
        *,
        key: str,
        request_hash: str,
        response_status: int,
        response_headers: dict[str, Any],
        response_body: bytes,
    ) -> None:
        """Cache a freshly-served response under ``key``."""
        expires_at = now_utc() + timedelta(hours=self.ttl_hours)
        await self.repository.store(
            key=key,
            request_hash=request_hash,
            response_status=response_status,
            response_headers=response_headers,
            response_body=response_body,
            expires_at=expires_at,
        )

    async def cleanup_expired(self) -> int:
        """Delete every past-due row. Returns the count for logging."""
        return await self.repository.delete_expired(now=now_utc())
