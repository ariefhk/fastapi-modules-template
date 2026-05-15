"""Health module — domain exceptions.

A single error type is enough today: the readiness probe needs a way to
say "the database isn't reachable" that maps onto a 503 envelope. Add
more (e.g. cache, queue, external-API probes) as new dependency checks
land in ``HealthService``.
"""

from exceptions.exception import AppError


class HealthError(AppError):
    """Base for health-domain errors."""


class DatabaseUnreachableError(HealthError):
    """Raised by the readiness probe when the DB ping (SELECT 1) fails.

    Maps to HTTP 503 — the service is up but not ready to serve traffic.
    Operators / orchestrators (k8s readinessProbe, load balancers) should
    stop routing requests until this clears.
    """

    code = "DATABASE_UNREACHABLE"
    status_code = 503
