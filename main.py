import logging

from fastapi import FastAPI

from api.router import api_router
from api.v1.router import api_router as v1_api_router
from commons.config import get_configs
from commons.lifespan import lifespan
from exceptions.exception_handlers import init_exception_handlers
from loggers.logging import configure_logging
from loggers.sentry import init_sentry
from middlewares.middleware import init_middlewares

logger = logging.getLogger(__name__)


def create_app() -> FastAPI:
    configs = get_configs()

    # Logging must be configured before anything else
    configure_logging(configs)

    # Sentry must be initialised before the app so any errors during app
    init_sentry(configs)

    # Create the FastAPI app, passing in the lifespan function that manages process-level startup/shutdown tasks like engine init, SSH tunnel, and scheduler.
    app = FastAPI(
        title=configs.APP_NAME,
        version=configs.VERSION,
        lifespan=lifespan,
    )

    # register all middleware (CORS, GZip, request logging, rate limiting, etc)
    init_middlewares(app, configs)

    # Wrap every error path (domain errors, validation errors, HTTP errors)
    init_exception_handlers(app)

    # register all routes
    v1_api_router_prefix = "/api/v1"

    app.include_router(api_router)
    app.include_router(v1_api_router, prefix=v1_api_router_prefix)
    return app


app = create_app()
