from sqlalchemy.ext.asyncio import AsyncEngine, AsyncSession, async_sessionmaker

# Engine and session factory are created LAZILY by ``init_db_session()`` instead
# of at import time. This is what lets dev_tunnel mode build the URL after
# the SSH tunnel has been opened and we know the auto-allocated local port,
# using the resolved port to construct connection params at startup.
engine: AsyncEngine | None = None
AsyncSessionLocal: async_sessionmaker[AsyncSession] | None = None
