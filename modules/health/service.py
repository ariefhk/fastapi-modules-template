"""Health module — service.

Two operations:

  * ``read_status()``     — pure compute. Builds the liveness payload from
                            ``Settings`` + the project's date helpers. No DB.
  * ``check_readiness()`` — runs the DB ping via the repository and wraps
                            failures in ``DatabaseUnreachableError`` so the
                            global handler maps them to a 503 envelope.

``_started_at`` is captured at module import time. That's per-worker, not
the literal process start — close enough for ops, and avoids coupling the
service to ``main.create_app()`` lifespan plumbing.
"""

import logging

from commons.config import get_configs
from commons.date import now_utc, to_iso
from modules.health.exception import DatabaseUnreachableError
from modules.health.repository import HealthRepository
from modules.health.schema import HealthRead, ReadinessRead

logger = logging.getLogger(__name__)

_started_at = now_utc()


class HealthService:
    """Read service status (pure) + run readiness checks (DB-backed)."""

    def __init__(self, *, repository: HealthRepository | None = None) -> None:
        # Liveness doesn't need the repo, so it stays optional. The readiness
        # method asserts it explicitly to fail loudly on misuse.
        self.repository = repository

    # --- Read -----------------------------------------------------------

    def read_status(self) -> HealthRead:
        """Build the liveness payload — no I/O."""
        configs = get_configs()
        current_time = now_utc()
        uptime_seconds = (current_time - _started_at).total_seconds()
        return HealthRead(
            status="ok",
            version=configs.VERSION,
            environment=configs.ENVIRONMENT,
            time=to_iso(current_time),
            uptime_seconds=uptime_seconds,
        )

    async def check_readiness(self) -> ReadinessRead:
        """Build the liveness payload AND ping the DB.

        On DB failure raises ``DatabaseUnreachableError`` — the global
        exception handler turns it into a 503 envelope. Ops / load
        balancers should treat 503 here as "stop sending traffic".
        """
        if self.repository is None:
            raise RuntimeError(
                "HealthService.check_readiness requires a HealthRepository"
            )

        try:
            await self.repository.ping()
        except Exception as err:
            logger.exception("readiness DB ping failed")
            message = "Database health probe failed"
            raise DatabaseUnreachableError(message) from err

        base = self.read_status()
        return ReadinessRead(
            status=base.status,
            version=base.version,
            environment=base.environment,
            time=base.time,
            uptime_seconds=base.uptime_seconds,
            database="ok",
        )
