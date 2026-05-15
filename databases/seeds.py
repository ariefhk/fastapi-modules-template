"""Database seed orchestrator + script entrypoint.

The project follows a modules-based seed pattern: each domain under
modules/<name>/ that ships sample data owns its own ``seed.py`` with a
single ``async def seed(session)`` function. This file is the central
orchestrator — ``seed_all(session)`` calls each module's ``seed`` in a
defined order so dependent modules can trust prerequisites are present.

Run via the wrapper script:
    scripts/seed.sh                 # dev (default)
    scripts/seed.sh -e dev_tunnel
    scripts/seed.sh -e prod         # confirms before running

Or directly:
    APP_ENV=dev .venv/bin/python -m databases.seeds

Seeds must be IDEMPOTENT — re-running this should not create duplicates.
That contract lives inside each module's ``seed`` function (lookup by
natural key, skip-if-present).

To add a new module's seeds:
  1. Create modules/<name>/seed.py with ``async def seed(session)``.
  2. Import it below and add a call in ``seed_all`` — pick the position
     based on data dependencies (e.g. seed users before seeding posts).
"""

import asyncio
import logging

from commons.config import get_configs
from commons.tunnel import close_ssh_tunnel, open_ssh_tunnel
from sqlalchemy.ext.asyncio import AsyncSession

from databases.session import build_database_url, init_db_session, open_background_db_session
from loggers.logging import configure_logging

# --- module seed imports (add new modules below) ----------------------------
# from modules.<your_module> import seed as <your_module>_seed

logger = logging.getLogger(__name__)


async def seed_all(session: AsyncSession) -> None:
    """Run every module's seed function in dependency order."""
    # --- module seed calls (add new modules below) --------------------------
    # await <your_module>_seed.seed(session)
    return


async def _main() -> None:
    """Open a session, run every module's seed, commit on success.

    When APP_ENV=dev_tunnel, opens an SSH tunnel for the duration of the
    run and points the engine at its auto-allocated local port — mirrors
    the same pattern used by Alembic env.py and the FastAPI lifespan.
    """
    configs = get_configs()
    configure_logging(configs)
    logger.info("starting database seed")

    tunnel = None
    try:
        if configs.ENVIRONMENT == "dev_tunnel":
            tunnel = open_ssh_tunnel(configs)
            db_url = build_database_url(
                host="127.0.0.1",
                port=tunnel.local_bind_port,
                name=configs.DB_NAME,
                user=configs.DB_USER,
                password=configs.DB_PASSWORD,
            )
        else:
            db_url = build_database_url(
                host=configs.DB_HOST,
                port=configs.DB_PORT,
                name=configs.DB_NAME,
                user=configs.DB_USER,
                password=configs.DB_PASSWORD,
            )

        # Seeds bypass the FastAPI lifespan, so initialise the engine here.
        init_db_session(db_url)
        async with open_background_db_session() as session:
            await seed_all(session)
        logger.info("seed complete")
    finally:
        # Always close the tunnel even if seeding fails.
        close_ssh_tunnel(tunnel)


if __name__ == "__main__":
    asyncio.run(_main())
