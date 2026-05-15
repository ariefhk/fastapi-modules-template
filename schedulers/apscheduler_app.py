"""APScheduler application factory.

Only used when ``configs.JOB_BACKEND == "apscheduler"``. The FastAPI lifespan
calls ``init_apscheduler(app)`` during startup; the scheduler is shut down in
the lifespan's ``finally`` block.

Uses AsyncIOScheduler so async job functions can be awaited directly. We
intentionally do NOT pass a ``jobstores=`` argument, which means APScheduler
uses its default ``MemoryJobStore``: jobs live in process memory and are
rebuilt from ``register_all_jobs`` on every boot. The persisted SQLAlchemy
jobstore was removed because it caused two recurring problems:

  1. Cross-service collision — multiple services share the same DB, so they
     all wrote to (and tried to restore from) the same ``apscheduler_jobs``
     table. Each service would mark the OTHER services' jobs as orphans and
     delete them.
  2. Stale orphan jobs — commenting out a ``register_jobs`` call did NOT
     remove the job from the persisted table, so disabled jobs kept running
     across restarts.

Trading "jobs survive restart" for "code is the source of truth" is the right
call here: every job is an IntervalTrigger driven by config, with no mutable
state worth persisting (no admin-API pause, no cursor, etc.).

WARNING: if you run uvicorn with --workers > 1, each worker spawns its own
scheduler and every job fires once per worker (4 workers → 4× duplicates).
Keep --workers 1 on the API process and run the scheduler here, or split the
scheduler into a dedicated replica with ``RUN_SCHEDULER=true`` and set
``RUN_SCHEDULER=false`` on every other replica.
"""

import logging

from apscheduler.schedulers.asyncio import AsyncIOScheduler
from fastapi import FastAPI

from commons.config import Configs, get_configs
from schedulers.apscheduler_registry import register_all_jobs

logger = logging.getLogger(__name__)


def build_scheduler(settings: Configs) -> AsyncIOScheduler:
    """Construct (but do not start) an AsyncIOScheduler from app settings."""
    return AsyncIOScheduler(timezone=settings.SCHEDULER_TIMEZONE)


def shutdown_apscheduler(scheduler: AsyncIOScheduler) -> None:
    """Stop the running APScheduler instance."""
    scheduler.shutdown(wait=False)


def init_apscheduler(app: FastAPI) -> AsyncIOScheduler | None:
    """Start the in-process scheduler and register all jobs.

    Returns the running scheduler so the lifespan can shut it down on exit,
    or None when ``RUN_SCHEDULER=false`` (this process is not responsible for
    running jobs).
    """
    configs = get_configs()

    if configs.RUN_SCHEDULER:
        scheduler = build_scheduler(configs)
        register_all_jobs(scheduler)
        scheduler.start()
        app.state.scheduler = scheduler
        return scheduler
    else:
        logger.info(
            "scheduler disabled by RUN_SCHEDULER=false — no jobs will "
            "fire in this process"
        )
        return None
