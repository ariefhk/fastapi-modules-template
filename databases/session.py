from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from typing import Any

from fastapi import FastAPI
from sqlalchemy.ext.asyncio import (
    AsyncEngine,
    AsyncSession,
    async_sessionmaker,
    create_async_engine,
)
from sshtunnel import SSHTunnelForwarder

import databases.constant as db_state
from commons.config import get_configs
from commons.tunnel import open_ssh_tunnel


def build_database_url(
    host: str, port: int, name: str, user: str, password: str
) -> str:

    return f"postgresql+asyncpg://{user}:{password}@{host}:{port}/{name}"


def init_db_session(database_url: str) -> AsyncEngine:
    """Create the global engine + session factory from ``database_url``.

    Idempotent for tests — safe to call again to rebuild against a different
    URL (the previous engine is disposed first so its pool doesn't leak).
    """
    configs = get_configs()
    echo_sql = configs.ENVIRONMENT == "dev"
    is_postgres = "postgresql" in database_url
    connect_args: dict[str, Any] = {}

    if is_postgres:
        # --- Per-connection Postgres safety knobs (asyncpg only) ----------
        #   statement_timeout                  : single query > 30s is cancelled.
        #   idle_in_transaction_session_timeout: tx idle > 60s is terminated.
        statement_timeout = "30000"  # ms
        idle_tx_timeout = "60000"  # ms

        connect_args["server_settings"] = {
            "statement_timeout": statement_timeout,
            "idle_in_transaction_session_timeout": idle_tx_timeout,
        }

    if db_state.engine is not None:
        # Clean up the previous pool before swapping. Safe to await-less call
        # here because dispose() schedules the close on the running loop and
        # the new engine doesn't depend on the old one being fully gone.
        try:
            db_state.engine.sync_engine.dispose()
        except Exception:
            pass

    db_state.engine = create_async_engine(
        database_url,
        # Re-check connections before handing them out — handles cloud
        # providers / SSH tunnels that drop idle connections.
        pool_pre_ping=True,
        # Recycle connections every hour even if they look healthy.
        pool_recycle=3600,
        pool_size=10,
        max_overflow=20,
        echo=echo_sql,
        connect_args=connect_args,
    )
    db_state.AsyncSessionLocal = async_sessionmaker(
        db_state.engine,
        class_=AsyncSession,
        expire_on_commit=False,
    )
    return db_state.engine


def init_db_session_and_tunnel(app: FastAPI) -> SSHTunnelForwarder | None:
    """Open the SSH tunnel (if dev_tunnel mode), build the DB URL, and initialise the engine.

    Returns the tunnel so the lifespan can close it on shutdown, or None when
    running without a tunnel (dev / prod direct connection).
    """
    configs = get_configs()

    tunnel = None
    if configs.ENVIRONMENT == "dev_tunnel":
        tunnel = open_ssh_tunnel(configs)

        app.state.ssh_tunnel = tunnel

        # Connect via the tunnel's auto-allocated local port.
        db_url = build_database_url(
            host="127.0.0.1",
            port=tunnel.local_bind_port,
            name=configs.DB_NAME,
            user=configs.DB_USER,
            password=configs.DB_PASSWORD,
        )
    else:
        # Direct connection (dev = local Postgres, prod = on the DB host).
        db_url = build_database_url(
            host=configs.DB_HOST,
            port=configs.DB_PORT,
            name=configs.DB_NAME,
            user=configs.DB_USER,
            password=configs.DB_PASSWORD,
        )

    init_db_session(db_url)
    return tunnel


async def new_db_session() -> AsyncSession:
    """Create and return a bare AsyncSession. Shared guard used by get_request_db and open_background_db_session."""
    if db_state.AsyncSessionLocal is None:
        raise RuntimeError(
            "Database engine not initialised — init_db_session() must be called "
            "from the lifespan before any DB session is requested."
        )
    return db_state.AsyncSessionLocal()


async def get_request_db() -> AsyncIterator[AsyncSession]:
    """FastAPI dependency: yields a DB session, commits on success, rolls back on error."""
    session = await new_db_session()
    async with session:
        try:
            yield session
            await session.commit()
        except Exception:
            await session.rollback()
            raise


@asynccontextmanager
async def open_background_db_session() -> AsyncIterator[AsyncSession]:
    """Open a database session for background code (jobs, scripts, seeds).

    Sibling of ``get_request_db`` for everything that runs outside a FastAPI
    request: scheduled jobs, seed scripts, ad-hoc CLI tools. Same
    semantics — commits on success, rolls back on exception — so callers
    don't need their own try/commit/except/rollback boilerplate.

    Usage::

        async with open_background_db_session() as session:
            repository = ItemRepository(session)
            service = ItemService(session=session, item_repository=repository)
            await service.do_work()

    Raises:
        RuntimeError: ``init_db_session()`` has not been called yet (the engine
            is created lazily; lifespan / seed scripts must call it first).
    """
    session = await new_db_session()
    async with session:
        try:
            yield session
            await session.commit()
        except Exception:
            await session.rollback()
            raise
