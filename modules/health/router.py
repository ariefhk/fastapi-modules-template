"""Health module — HTTP endpoints.

Two probes, mounted at the ROOT (NOT under /api/v1) so they don't move
when the API version bumps — k8s probe configs and load-balancer health
checks should be stable across API revisions:

  * ``GET /health/live``   — process liveness. No DB call. Returns 200 as
                             long as the FastAPI worker is serving
                             requests. Use for k8s livenessProbe / docker
                             HEALTHCHECK.

  * ``GET /health/ready``  — readiness. Pings the DB. Returns 200 only if
                             the DB is reachable; 503 with
                             ``code=DATABASE_UNREACHABLE`` otherwise. Use
                             for k8s readinessProbe / load balancer health
                             checks so traffic stops flowing the moment
                             the DB drops.

Both endpoints go through the standard ``APIResponse`` envelope per CLAUDE.md.
The mount happens in ``api/router.py`` (the root, non-versioned router),
not in ``api/v1/router.py`` (versioned).
"""

from fastapi import APIRouter, Depends, Request
from sqlalchemy.ext.asyncio import AsyncSession

from commons.responses import APIResponse, SuccessResponse
from databases.session import get_request_db
from modules.health.repository import HealthRepository
from modules.health.schema import HealthRead, ReadinessRead
from modules.health.service import HealthService

router = APIRouter(prefix="/health", tags=["health"])


@router.get("/live", response_model=SuccessResponse[HealthRead])
async def live(request: Request) -> SuccessResponse[HealthRead]:
    """Liveness probe — proves the process is up. No dependency checks."""
    service = HealthService()
    result = service.read_status()
    return APIResponse.success(request, result)


@router.get("/ready", response_model=SuccessResponse[ReadinessRead])
async def ready(
    request: Request,
    db: AsyncSession = Depends(get_request_db),
) -> SuccessResponse[ReadinessRead]:
    """Readiness probe — proves the DB is reachable too.

    Raises ``DatabaseUnreachableError`` (503) on DB ping failure; the
    global exception handler converts it to the standard error envelope.
    """
    repository = HealthRepository(db)
    service = HealthService(repository=repository)
    result = await service.check_readiness()
    return APIResponse.success(request, result)
