"""Health-module scheduled jobs.

Heartbeat is owned here because it is a liveness signal for the app itself,
which is the health module's domain. It proves the scheduler loop is alive
at a glance — a missing log line is the cheapest "scheduler is wedged" alert
you can build.
"""

import logging

from apscheduler.schedulers.asyncio import AsyncIOScheduler

from commons.date import now_utc, to_iso

logger = logging.getLogger(__name__)


async def heartbeat() -> None:
    """Periodic liveness signal — emits one INFO log per tick."""
    logger.info("heartbeat at %s", to_iso(now_utc()))


def register_jobs(scheduler: AsyncIOScheduler) -> None:
    """Register this module's jobs against the given scheduler."""
    scheduler.add_job(
        heartbeat,
        trigger="interval",
        minutes=1,
        id="health.heartbeat",
        replace_existing=True,
    )
