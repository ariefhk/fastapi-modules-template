"""Health module — response shapes.

Two read schemas, one for each endpoint:

  * ``HealthRead``     — process liveness; no dependency state. Returned by
                         GET /api/v1/health/live.
  * ``ReadinessRead``  — readiness; extends ``HealthRead`` with the result
                         of dependency probes (currently just the database).
                         Returned by GET /api/v1/health/ready.

There is no Create / Update / Base — health is read-only. Time fields are
ISO 8601 strings (not raw ``datetime``) because the response envelope is
serialised through pydantic and we'd rather have a single canonical
formatting (UTC, second precision) for ops dashboards.
"""

from pydantic import BaseModel, ConfigDict


class HealthRead(BaseModel):
    """Liveness payload — proves the process is up and serving requests."""

    model_config = ConfigDict(from_attributes=True)

    status: str               # always "ok" — non-ok means the route 5xx'd
    version: str              # Settings.VERSION
    environment: str          # Settings.ENVIRONMENT (dev | dev_tunnel | prod)
    time: str                 # current UTC time, ISO 8601 with offset
    uptime_seconds: float     # seconds since this worker imported the service


class ReadinessRead(HealthRead):
    """Readiness payload — same as liveness plus dependency-probe results."""

    database: str             # "ok" — anything else means the route 503'd
