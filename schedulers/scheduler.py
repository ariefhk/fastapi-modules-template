import logging

from fastapi import FastAPI

from commons.config import get_configs
from schedulers.apscheduler_app import init_apscheduler, shutdown_apscheduler

logger = logging.getLogger(__name__)


def init_scheduler(app: FastAPI):
    """Dispatch scheduler startup to the configured backend.

    Returns the scheduler instance (APScheduler) or None (Celery / disabled).
    """
    configs = get_configs()

    if configs.JOB_BACKEND == "apscheduler":
        return init_apscheduler(app)
    else:
        logger.info(
            "job backend = celery — APScheduler not started in this "
            "process; run scripts/celery.sh as a separate deploy unit"
        )
        return None


def shutdown_scheduler(scheduler) -> None:
    """Dispatch scheduler teardown to the configured backend.

    Called from the FastAPI lifespan's finally block. Each backend handles
    its own shutdown; Celery and any future backends that manage their own
    process are no-ops here.
    """
    if scheduler is None:
        return

    configs = get_configs()

    if configs.JOB_BACKEND == "apscheduler":
        shutdown_apscheduler(scheduler)
    # elif configs.JOB_BACKEND == "other_backend":
    #     shutdown_other_backend(scheduler)
