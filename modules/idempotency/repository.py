"""Idempotency module — repository.

Three operations:

  * ``get(key)``                      — return the row or ``None``.
  * ``store(...)``                    — insert a fresh cached response.
  * ``delete_expired()``              — sweep rows past ``expires_at``.

All SQL lives here per the project layering rule (CLAUDE.md). The service
calls these methods and decides what to do with the results.
"""

from datetime import datetime
from typing import Any

from sqlalchemy import delete, select
from sqlalchemy.ext.asyncio import AsyncSession

from modules.idempotency.model import IdempotencyKey


class IdempotencyRepository:
    def __init__(self, session: AsyncSession) -> None:
        self.session = session

    async def get(self, key: str) -> IdempotencyKey | None:
        """Return the row for ``key`` or ``None`` if not present."""
        statement = select(IdempotencyKey).where(IdempotencyKey.key == key)
        result = await self.session.execute(statement)
        return result.scalar_one_or_none()

    async def store(
        self,
        *,
        key: str,
        request_hash: str,
        response_status: int,
        response_headers: dict[str, Any],
        response_body: bytes,
        expires_at: datetime,
    ) -> IdempotencyKey:
        """Insert a fresh cached response. Caller commits."""
        row = IdempotencyKey(
            key=key,
            request_hash=request_hash,
            response_status=response_status,
            response_headers=response_headers,
            response_body=response_body,
            expires_at=expires_at,
        )
        self.session.add(row)
        await self.session.flush()
        await self.session.refresh(row)
        return row

    async def delete_expired(self, *, now: datetime) -> int:
        """Delete every row whose ``expires_at`` is in the past.

        Returns the number of rows deleted so the cleanup job can log a
        useful summary line.
        """
        statement = delete(IdempotencyKey).where(IdempotencyKey.expires_at < now)
        # ``execute`` of a DELETE returns a CursorResult at runtime, which
        # carries .rowcount; the static return type is the more general
        # Result[Any] which doesn't expose it. Read via ``getattr`` so the
        # type checker stays happy without a blanket ignore.
        result = await self.session.execute(statement)
        rowcount = getattr(result, "rowcount", 0)
        if rowcount is None:
            return 0
        return int(rowcount)
