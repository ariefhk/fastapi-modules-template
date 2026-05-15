"""FastAPI ``lifespan`` — process-level startup / shutdown.

Pulled out of ``main.py`` so app construction (middleware wiring, router
mounting, exception handlers) stays focused. Anything that needs to run
once per PROCESS — engine init, SSH tunnel, scheduler — lives here.

Order of operations on startup:

  1. Open the SSH tunnel (only when ``ENVIRONMENT=dev_tunnel``) so we
     know which local port was auto-allocated for forwarding to
     ``(DB_HOST, DB_PORT)``.
  2. Build the engine URL from settings — substituting the tunnel's
     local port for the DB host/port when in dev_tunnel mode.
  3. Start the in-process APScheduler (only when
     ``JOB_BACKEND="apscheduler"`` AND ``RUN_SCHEDULER=true``). When
     ``JOB_BACKEND="celery"`` the scheduler is delegated to a separate
     Celery worker + beat process (see ``scripts/celery.sh``) and this
     lifespan starts no scheduler at all.

Teardown runs the reverse order inside ``finally``.
"""

import logging
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager

from fastapi import FastAPI

from commons.tunnel import close_ssh_tunnel
from databases.session import init_db_session_and_tunnel
from schedulers.scheduler import init_scheduler, shutdown_scheduler

logger = logging.getLogger(__name__)


@asynccontextmanager
async def lifespan(app: FastAPI) -> AsyncIterator[None]:
    """Process-level startup/shutdown for the FastAPI app."""
    tunnel = init_db_session_and_tunnel(app)
    scheduler = init_scheduler(app)

    try:
        yield
    finally:
        shutdown_scheduler(scheduler)
        close_ssh_tunnel(tunnel)
