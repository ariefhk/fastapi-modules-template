"""Alembic environment for the modules-based template.

This file:
  1. Reads the database URL from ``commons.config.get_configs()`` so migrations
     follow the same APP_ENV convention as the running app
     (APP_ENV=dev|dev_tunnel|prod selects which .env file is loaded).
  2. Imports ``databases.registry`` so every module's ``models.py`` is registered on
     ``Base.metadata`` before autogenerate runs.
  3. Drives migrations through SQLAlchemy's async engine (the app uses
     ``asyncpg`` / ``aiosqlite``).

Common commands:
    APP_ENV=dev        alembic revision --autogenerate -m "add users table"
    APP_ENV=dev        alembic upgrade head
    APP_ENV=dev_tunnel alembic upgrade head
    APP_ENV=prod       alembic upgrade head
"""

import asyncio
from logging.config import fileConfig

from alembic import context
from sqlalchemy import pool
from sqlalchemy.engine import Connection
from sqlalchemy.ext.asyncio import async_engine_from_config

from commons.config import get_configs
from commons.tunnel import close_ssh_tunnel, open_ssh_tunnel
from databases.base import Base
from databases.session import build_database_url

# Importing the registry triggers each module's models.py to be loaded, which
# registers all tables on Base.metadata. Without this import, autogenerate
# would only see tables whose modules happen to be imported elsewhere.
import databases.registry  # noqa: F401

# Alembic Config object — provides access to values within the .ini file.
config = context.config

# Configure Python logging via the alembic.ini file.
if config.config_file_name is not None:
    fileConfig(config.config_file_name)

# Build the runtime DB URL. For dev_tunnel we open an SSH tunnel here for
# the duration of the migration and use its auto-allocated local port — the
# same handling main.py uses at app boot. The tunnel is closed in a
# ``finally`` block at the bottom of this module so it always releases.
configs = get_configs()
_alembic_tunnel = None
if configs.ENVIRONMENT == "dev_tunnel":
    _alembic_tunnel = open_ssh_tunnel(configs)
    _db_url = build_database_url(
        host="127.0.0.1",
        port=_alembic_tunnel.local_bind_port,
        name=configs.DB_NAME,
        user=configs.DB_USER,
        password=configs.DB_PASSWORD,
    )
else:
    _db_url = build_database_url(
        host=configs.DB_HOST,
        port=configs.DB_PORT,
        name=configs.DB_NAME,
        user=configs.DB_USER,
        password=configs.DB_PASSWORD,
    )
config.set_main_option("sqlalchemy.url", _db_url)

# Metadata that autogenerate compares against the live database.
target_metadata = Base.metadata


def run_migrations_offline() -> None:
    """Run migrations without a live DB connection — emits SQL to stdout."""
    url = config.get_main_option("sqlalchemy.url")
    context.configure(
        url=url,
        target_metadata=target_metadata,
        literal_binds=True,
        dialect_opts={"paramstyle": "named"},
        compare_type=True,
        compare_server_default=True,
        include_object=_include_object,
    )
    with context.begin_transaction():
        context.run_migrations()


def _include_object(object_, name, type_, reflected, compare_to):
    """Skip objects that exist only in the DB but not in our metadata.

    Without this, autogenerate would emit DROPs for any table it finds in
    the database that isn't in Base.metadata — including things we
    intentionally don't manage from migrations, such as APScheduler's
    ``apscheduler_jobs`` table (created at runtime by SQLAlchemyJobStore).
    """
    if type_ == "table" and reflected and compare_to is None:
        return False
    return True


def do_run_migrations(connection: Connection) -> None:
    """Configure the migration context against an open sync-style connection."""
    context.configure(
        connection=connection,
        target_metadata=target_metadata,
        compare_type=True,
        compare_server_default=True,
        include_object=_include_object,
    )
    with context.begin_transaction():
        context.run_migrations()


async def run_migrations_online() -> None:
    """Run migrations against a real async engine."""
    connectable = async_engine_from_config(
        config.get_section(config.config_ini_section, {}),
        prefix="sqlalchemy.",
        poolclass=pool.NullPool,
    )

    async with connectable.connect() as connection:
        await connection.run_sync(do_run_migrations)

    await connectable.dispose()


try:
    if context.is_offline_mode():
        run_migrations_offline()
    else:
        asyncio.run(run_migrations_online())
finally:
    # Always close the tunnel even if migrations fail.
    close_ssh_tunnel(_alembic_tunnel)
