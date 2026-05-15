"""Shared pytest fixtures.

Two fixtures keep most tests one-liner-shaped:

  * ``app``    — a fresh ``FastAPI`` instance per test (function scope) so
                 dependency overrides set in one test never leak into the
                 next. ``RUN_SCHEDULER`` is forced off so APScheduler
                 doesn't try to fire jobs against a fake DB.

  * ``client`` — ``TestClient(app)``. Use this in route tests instead of
                 instantiating one yourself; the fixture handles app
                 lifespan startup/shutdown for you.

Tests that need a fake DB session for endpoints depending on ``get_db``
should override that dependency themselves — see ``test_health.py`` for
the canonical pattern.
"""

import os
from collections.abc import Iterator

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

# Provide the env vars required by ``Settings`` BEFORE the app is imported.
# Real values aren't needed — Settings just refuses to construct without
# them present, and tests don't open real DB connections.
os.environ.setdefault("DB_NAME", "test")
os.environ.setdefault("DB_USER", "test")
os.environ.setdefault("DB_PASSWORD", "test")
os.environ.setdefault("SECRET_KEY", "test-secret")
os.environ.setdefault("RUN_SCHEDULER", "false")
os.environ.setdefault("LOG_FORMAT", "text")  # noisier JSON during pytest -s


@pytest.fixture()
def app() -> FastAPI:
    """A fresh FastAPI instance per test."""
    # Imported INSIDE the fixture so ``Settings`` reads the env vars set
    # above before construction. If we imported at module top-level the
    # cached singleton would be built without our test values.
    from main import create_app  # noqa: PLC0415

    return create_app()


@pytest.fixture()
def client(app: FastAPI) -> Iterator[TestClient]:
    """A TestClient bound to the per-test app.

    ``raise_server_exceptions=False`` mirrors production behaviour — an
    uncaught exception in a route handler is converted to a 500 envelope
    by ``register_exception_handlers``, and the test should see that
    envelope as the response. The default ``True`` re-raises the exception
    out of the test client, which makes "verify the 500 envelope" tests
    impossible to write.

    Wrapped in a ``with`` so app startup / shutdown lifecycle hooks fire
    once per test. Without this the lifespan never runs and the engine
    initialisation for non-DB tests would still warn.
    """
    with TestClient(app, raise_server_exceptions=False) as test_client:
        yield test_client
