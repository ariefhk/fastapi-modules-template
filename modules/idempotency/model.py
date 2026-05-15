"""SQLAlchemy model for the ``idempotency_keys`` table.

One row per (client-supplied) Idempotency-Key that has been served. The
captured response — status, headers, body — is replayed verbatim to any
later retry that arrives with the same key + the same request fingerprint.

Schema notes:
  * ``key`` is the primary key — clients are required to supply unique
    values per logical operation (UUIDv4 is the canonical choice).
  * ``request_hash`` lets us detect "key reuse for a different request",
    which is a client bug we surface as a 409 instead of silently
    returning the wrong cached response.
  * ``response_body`` is BYTEA so JSON, binary, redirects (3xx with empty
    bodies), all serialise identically.
  * ``expires_at`` drives the cleanup sweep. Indexed so the cleanup
    query stays cheap even when the table is large.
"""

from datetime import datetime
from typing import Any

from databases.base import Base, TimestampMixin
from sqlalchemy import JSON, DateTime, Integer, LargeBinary, Text
from sqlalchemy.orm import Mapped, mapped_column


class IdempotencyKey(Base, TimestampMixin):
    """Cached HTTP response for one Idempotency-Key."""

    __tablename__ = "idempotency_keys"

    # Client-supplied key. Clients should generate one UUIDv4 per logical
    # operation; reuse with a DIFFERENT request body is detected via
    # ``request_hash`` and rejected.
    key: Mapped[str] = mapped_column(Text, primary_key=True)

    # sha256(method + ":" + path + "?" + query + "\n" + body) — see
    # ``service.compute_request_hash`` for the canonical form.
    request_hash: Mapped[str] = mapped_column(Text, nullable=False)

    # Captured response: HTTP status, the headers we want to replay
    # (Content-Type at minimum; not Set-Cookie etc.), and the raw body.
    response_status: Mapped[int] = mapped_column(Integer, nullable=False)
    response_headers: Mapped[dict[str, Any]] = mapped_column(
        JSON, nullable=False, default=dict
    )
    response_body: Mapped[bytes] = mapped_column(LargeBinary, nullable=False)

    # When the row becomes eligible for the cleanup sweep. After this
    # instant the key is treated as if it never existed; a retry past
    # this point goes through the handler again.
    expires_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, index=True
    )
