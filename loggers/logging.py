"""Centralized logging configuration.

Called once from ``main.create_app()`` during startup, before any module
emits a log line. Uses ``logging.config.dictConfig`` so every knob lives
in one place: the root level, the format (text vs JSON), per-logger
overrides for noisy third-party libraries.

Application code does not call this — it just does:

    import logging
    logger = logging.getLogger(__name__)

and the configuration set up here governs the output. Every log record
gets a ``request_id`` field (defaulting to "-" outside any request)
because ``RequestIDLogFilter`` is attached to the root logger.

Output formats (driven by ``Settings.LOG_FORMAT``):

  * ``json`` (production) — one JSON object per line:
        {"timestamp":"2026-05-06T07:30:00+00:00","level":"INFO",
         "logger":"modules.health.service","message":"...",
         "request_id":"a1b2…"}
    Datadog / CloudWatch / Loki / ELK pick this up natively.

  * ``text`` — single-line human form, useful for local development.
"""

import json
import logging
from datetime import datetime, timezone
from logging.config import dictConfig

from commons.config import Configs


class JsonFormatter(logging.Formatter):
    """One JSON object per log line.

    Fields:
      * ``timestamp``   — ISO 8601 UTC, second precision (matches the
                          project's ``commons.date.to_iso`` convention).
      * ``level``       — INFO / WARNING / etc.
      * ``logger``      — dotted module path (``record.name``).
      * ``message``     — the formatted message string.
      * ``request_id``  — supplied by ``RequestIDLogFilter``; "-" outside
                          any request.
      * ``exception``   — present only when a traceback is attached.

    Anything the caller passed via ``logger.info("...", extra={"x": 1})``
    is also surfaced as a top-level field, so adding structured fields
    later costs no formatter change.
    """

    # Keys that are always present on a LogRecord — we copy our own subset
    # from these and ignore the rest. Frozenset so the membership test in
    # ``format()`` is O(1).
    _STANDARD_KEYS = frozenset(
        {
            "name",
            "msg",
            "args",
            "levelname",
            "levelno",
            "pathname",
            "filename",
            "module",
            "exc_info",
            "exc_text",
            "stack_info",
            "lineno",
            "funcName",
            "created",
            "msecs",
            "relativeCreated",
            "thread",
            "threadName",
            "processName",
            "process",
            "request_id",  # we add this explicitly; don't double-copy
            "message",  # set by Formatter.format(); we already use it
            "asctime",  # set by Formatter.format(); we use timestamp instead
            "taskName",  # 3.12+; harmless to ignore
        }
    )

    def format(self, record: logging.LogRecord) -> str:
        timestamp = datetime.fromtimestamp(record.created, tz=timezone.utc).isoformat(
            timespec="seconds"
        )

        payload: dict[str, object] = {
            "timestamp": timestamp,
            "level": record.levelname,
            "logger": record.name,
            "message": record.getMessage(),
            "request_id": getattr(record, "request_id", "-"),
        }

        # Pass through any caller-supplied ``extra={...}`` fields. Caller
        # is responsible for keeping them JSON-serialisable; we let
        # ``json.dumps(default=str)`` handle the rest.
        for key, value in record.__dict__.items():
            if key in self._STANDARD_KEYS:
                continue
            if key.startswith("_"):
                continue
            payload[key] = value

        if record.exc_info is not None:
            payload["exception"] = self.formatException(record.exc_info)

        try:
            return json.dumps(payload, default=str)
        except Exception:
            # Last-resort fallback: never let a bad payload silently drop
            # the log line. Stringify everything and ship.
            return json.dumps(
                {
                    "timestamp": timestamp,
                    "level": record.levelname,
                    "logger": record.name,
                    "message": str(record.getMessage()),
                    "request_id": str(getattr(record, "request_id", "-")),
                    "log_serialise_error": "fallback used",
                }
            )


def configure_logging(settings: Configs) -> None:
    """Apply the project's logging configuration based on app settings."""
    level = settings.LOG_LEVEL.upper()

    if settings.LOG_FORMAT == "json":
        formatter_config: dict[str, object] = {
            "()": "loggers.logging.JsonFormatter",
        }
    else:
        formatter_config = {
            "format": (
                "%(asctime)s | %(levelname)-8s | %(name)s | "
                "[req=%(request_id)s] %(message)s"
            ),
            "datefmt": "%Y-%m-%d %H:%M:%S",
        }

    dictConfig(
        {
            "version": 1,
            # Keep loggers created before this call (e.g. by uvicorn at boot)
            # so their handlers aren't silently dropped.
            "disable_existing_loggers": False,
            "filters": {
                "request_id": {
                    "()": "loggers.request_id.RequestIDLogFilter",
                },
            },
            "formatters": {
                "default": formatter_config,
            },
            "handlers": {
                "console": {
                    "class": "logging.StreamHandler",
                    "formatter": "default",
                    "filters": ["request_id"],
                },
            },
            "loggers": {
                # Root logger — every app module inherits from this unless
                # explicitly overridden below.
                "": {
                    "level": level,
                    "handlers": ["console"],
                },
                # Quiet very chatty third-party loggers. Bump to INFO/DEBUG
                # only when actively troubleshooting one of them.
                "uvicorn.access": {"level": "WARNING"},
                "sqlalchemy.engine": {"level": "WARNING"},
                "apscheduler": {"level": "INFO"},
            },
        }
    )

    logging.getLogger(__name__).info(
        "logging configured (level=%s, format=%s, environment=%s)",
        level,
        settings.LOG_FORMAT,
        settings.ENVIRONMENT,
    )
