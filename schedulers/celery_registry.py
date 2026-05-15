"""Central registration point for every Celery task.

Parallel to ``schedulers/apscheduler_registry.py`` (which targets APScheduler). When the
project runs with ``JOB_BACKEND="celery"``, ``schedulers/celery_app.py`` calls
``register_all_celery_tasks(celery_app)`` at module-import time so that
``celery -A schedulers.celery_app worker -B`` discovers every task and every
beat-scheduled entry.

The project supports two task-ownership patterns, both registered here:

  1. App-level tasks — no business domain owner (heartbeat, cleanup
     tasks, metrics flush). They live directly under ``schedulers/`` (e.g.
     ``schedulers/heartbeat_celery.py``) and expose
     ``register_celery_tasks(celery_app)``.

  2. Module-level tasks — owned by a single domain. They live in
     ``modules/<name>/celery_jobs.py`` and expose
     ``register_celery_tasks(celery_app)``. The pattern matches
     ``databases/registry.py``: one import + one call per module, easy to
     read, easy to extend.

This file is the only place that calls each ``register_celery_tasks``.
Modules and task files should never touch the Celery app directly.

When you add a new Celery task file:
    * App-level → drop it in ``schedulers/<name>_celery.py``; import +
      register below under "App-level tasks".
    * Module-level → drop it in ``modules/<name>/celery_jobs.py``;
      import + register below under "Module-level tasks".
"""

from typing import TYPE_CHECKING

# ``celery`` is an optional dependency (see requirements.txt). Importing
# it only inside ``TYPE_CHECKING`` keeps this file safe to import in an
# apscheduler-only deployment where the package isn't installed, while
# still letting type-checkers resolve the ``Celery`` annotation.
if TYPE_CHECKING:
    from celery import Celery  # type: ignore[import-not-found]


# --- App-level task imports (add below) -------------------------------------
# from schedulers import heartbeat_celery as heartbeat_celery_tasks

# --- Module-level task imports (add below) ----------------------------------
# from modules.<your_module> import celery_jobs as <your_module>_celery_tasks


def register_all_celery_tasks(celery_app: "Celery") -> None:
    """Register every Celery task and beat-schedule entry.

    Called once at celery_app construction time, before the Celery worker
    starts handling tasks. Order does not matter for tasks that are
    independent (which is the common case); pick an order that reads
    logically.

    A typical task module exposes::

        def register_celery_tasks(celery_app: Celery) -> None:
            @celery_app.task(name="example.tick")
            def tick() -> None:
                logger.info("tick")

            celery_app.conf.beat_schedule["example.tick"] = {
                "task": "example.tick",
                "schedule": 60.0,  # seconds
            }
    """
    # --- App-level tasks --------------------------------------------------
    # heartbeat_celery_tasks.register_celery_tasks(celery_app)

    # --- Module-level tasks -----------------------------------------------
    # <your_module>_celery_tasks.register_celery_tasks(celery_app)
    return
