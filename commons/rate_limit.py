"""Rate limiting via ``slowapi``.

Exposes a module-level ``limiter`` singleton built from app settings. Routes
opt in per-endpoint with the decorator pattern::

    from commons.rate_limit import limiter

    @router.get("/{id}")
    @limiter.limit("5/minute")
    async def get_thing(request: Request, id: int) -> ...:
        ...

The decorated route MUST take a ``request: Request`` parameter so slowapi
can extract the client IP via ``get_remote_address``.

Storage backend
---------------
Default storage is in-memory (``memory://``) — fine for a single uvicorn
worker. With ``--workers > 1`` each worker has its own counter, so the
effective limit is N× the configured one. For multi-worker or multi-instance
deployments, set ``RATE_LIMIT_STORAGE_URI=redis://host:6379`` and run a
shared Redis.

Disabling
---------
Set ``RATE_LIMIT_ENABLED=false`` to short-circuit the limiter (every
``@limiter.limit(...)`` call becomes a no-op). Useful in tests where you
don't want the limiter interfering with rapid-fire fixtures.
"""

from collections.abc import Callable

from slowapi import Limiter
from slowapi.util import get_remote_address

from commons.config import get_configs

_configs = get_configs()

# slowapi declares default_limits as list[str | Callable[..., str]]; list is
# invariant in its element type, so a plain list[str] is not assignable.
_default_limits: list[str | Callable[..., str]] = []
if _configs.RATE_LIMIT_DEFAULT != "":
    _default_limits.append(_configs.RATE_LIMIT_DEFAULT)

limiter = Limiter(
    key_func=get_remote_address,
    storage_uri=_configs.RATE_LIMIT_STORAGE_URI,
    default_limits=_default_limits,
    enabled=_configs.RATE_LIMIT_ENABLED,
)
