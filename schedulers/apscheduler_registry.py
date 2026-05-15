"""Central registration point for every APScheduler job.

Parallel to ``schedulers/celery_registry.py`` (which targets Celery). When the
project runs with ``JOB_BACKEND="apscheduler"``, ``schedulers/apscheduler_app.py``
calls ``register_all_jobs(scheduler)`` at startup, before ``scheduler.start()``.

The project supports two job-ownership patterns, both registered here:

  1. App-level jobs — no business domain owner (heartbeat, cleanup tasks,
     metrics flush). They live directly under ``schedulers/`` (e.g.
     ``schedulers/heartbeat.py``) and expose ``register_jobs(scheduler)``.

  2. Module-level jobs — owned by a single domain. They live in
     ``modules/<name>/jobs.py`` and expose ``register_jobs(scheduler)``.
     The pattern matches ``databases/registry.py``: one import + one call per
     module, easy to read, easy to extend.

This file is the only place that calls each ``register_jobs``. Modules and
job files should never touch the scheduler directly.

When you add a new job file:
    * App-level → drop it in ``schedulers/<name>.py``; import + register below
      under "App-level jobs".
    * Module-level → drop it in ``modules/<name>/jobs.py``; import +
      register below under "Module-level jobs".
"""

from apscheduler.schedulers.asyncio import AsyncIOScheduler


def register_all_jobs(scheduler: AsyncIOScheduler) -> None:
    """Register every scheduled job against the given scheduler.

    Called once at app startup, before ``scheduler.start()``. Order does not
    matter for jobs that are independent (which is the common case); pick an
    order that reads logically.
    """
    # --- App-level jobs ---------------------------------------------------

    # --- Module-level jobs ------------------------------------------------
    # from modules.health import jobs as health_jobs
    # health_jobs.register_jobs(scheduler)
    # <your_module>_jobs.register_jobs(scheduler)
    return
