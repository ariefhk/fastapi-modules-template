"""Celery application factory.

Only used when ``configs.JOB_BACKEND == "celery"``. The FastAPI process
itself does NOT import this file — it is loaded by the Celery CLI:

    celery -A schedulers.celery_app worker -B -l info

(See ``scripts/celery.sh``.) ``-B`` runs Celery beat alongside the worker
in the same process; in production with multiple replicas, run beat on
EXACTLY ONE replica (separate ``celery -A schedulers.celery_app beat``) and
plain ``celery -A schedulers.celery_app worker`` on the rest. This mirrors the
APScheduler ``RUN_SCHEDULER`` gate — duplicate beats fire every job N
times.

Why a module-level singleton: the Celery CLI imports this module by name
and looks for a ``Celery`` instance on it (``celery_app`` here). All
tasks must be registered against that instance BEFORE the CLI starts
handing out work, so registration runs at import time via
``register_all_celery_tasks``.

Why ``from celery import Celery`` lives INSIDE ``_build_celery_app``:
in an APScheduler-only deployment the celery package is not installed
(``requirements.txt`` ships those lines commented out). A top-level
``import celery`` would then fail at IDE indexing / ruff / mypy time
even though no production code path needs it. By gating both the
import AND the build on ``JOB_BACKEND == "celery"`` we keep this file
safely importable in either configuration.
"""

import logging

from commons.config import get_configs

logger = logging.getLogger(__name__)


def _build_celery_app():
    """Construct the Celery app from configs.

    The ``from celery import ...`` import is intentionally local: this
    function only runs when ``JOB_BACKEND=celery``, and reaching that
    branch means the celery deps have been installed (see
    ``requirements.txt``). Static analysers that don't see the package
    don't trip over a top-level import.
    """
    # ``celery`` is an optional dependency (commented out in
    # requirements.txt by default). Pylance / Pyright flag the import as
    # unresolved when the package isn't installed, but at this point
    # ``JOB_BACKEND == "celery"`` so we know the user has installed it.
    # type: ignore is the standard way to silence the static-analysis
    # warning without changing runtime behaviour.
    from celery import Celery  # type: ignore[import-not-found]

    from schedulers.celery_registry import register_all_celery_tasks

    configs = get_configs()

    if configs.CELERY_BROKER_URL == "":
        message = (
            "CELERY_BROKER_URL is empty but JOB_BACKEND=celery — set the "
            "broker URL in your .env (e.g. redis://localhost:6379/0)"
        )
        raise RuntimeError(message)

    # Empty CELERY_TIMEZONE falls back to SCHEDULER_TIMEZONE so users only
    # set the second key when they need to differ from APScheduler's zone.
    if configs.CELERY_TIMEZONE != "":
        beat_timezone = configs.CELERY_TIMEZONE
    else:
        beat_timezone = configs.SCHEDULER_TIMEZONE

    # Empty result backend is allowed — Celery will run "fire and forget"
    # tasks. Pass None rather than "" so Celery doesn't try to parse the
    # empty string as a backend URL.
    if configs.CELERY_RESULT_BACKEND != "":
        result_backend = configs.CELERY_RESULT_BACKEND
    else:
        result_backend = None

    app = Celery(
        configs.APP_NAME,
        broker=configs.CELERY_BROKER_URL,
        backend=result_backend,
    )
    app.conf.timezone = beat_timezone
    # Empty schedule by default; register_all_celery_tasks fills it in.
    app.conf.beat_schedule = {}

    register_all_celery_tasks(app)
    logger.info(
        "celery app built (broker=%s, beat_entries=%d)",
        configs.CELERY_BROKER_URL,
        len(app.conf.beat_schedule),
    )
    return app


_configs = get_configs()

# Only construct (and only import celery) when the running config opts in.
# In apscheduler mode this attribute is None; if anyone runs
# ``celery -A schedulers.celery_app`` against an apscheduler-configured env the
# CLI will fail with a clear "expected Celery instance, got None" error.
if _configs.JOB_BACKEND == "celery":
    celery_app = _build_celery_app()
else:
    celery_app = None
