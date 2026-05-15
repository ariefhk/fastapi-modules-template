"""Health module — repository.

Health doesn't own any DB tables, so this repo doesn't query a model. Its
single job is the connectivity probe (SELECT 1) — kept here, not in the
service, so the layering rule from CLAUDE.md ("no SQL outside repositories")
still holds.
"""

from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession


class HealthRepository:
    """Thin wrapper holding the request-scoped session for the DB ping."""

    def __init__(self, session: AsyncSession) -> None:
        self.session = session

    async def ping(self) -> None:
        """Run a no-row, no-table SELECT 1 against the current connection.

        Cheap (no I/O on the database side beyond a parse + execute) and
        round-trips through asyncpg → pool → connection so a failure here
        means the connection itself is unhealthy, not just one table.
        """
        await self.session.execute(text("SELECT 1"))
