"""Tests for the root-mounted health probes (/health/live, /health/ready).

Three behaviours covered:

  * ``test_live_returns_envelope``      — /health/live returns 200 with
                                           the standard success envelope
                                           and the right ``data`` shape.
  * ``test_ready_db_ok``                — /health/ready returns 200 when
                                           the DB ping succeeds.
  * ``test_ready_db_unreachable_503``   — /health/ready returns 503 with
                                           ``code=DATABASE_UNREACHABLE``
                                           when the DB ping raises.

A fake AsyncSession is wired in via ``app.dependency_overrides[get_request_db]``
instead of a real DB connection — this test is about envelope behaviour,
not asyncpg connectivity. A separate integration test (out of scope here)
should run /health/ready against a real Postgres.
"""

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from databases.session import get_request_db


class _OkSession:
    """Stand-in for AsyncSession where SELECT 1 succeeds."""

    async def execute(self, _stmt: object) -> None:
        return None

    async def commit(self) -> None:
        return None

    async def rollback(self) -> None:
        return None


class _BrokenSession:
    """Stand-in for AsyncSession that raises on the ping."""

    async def execute(self, _stmt: object) -> None:
        raise RuntimeError("connection refused")

    async def commit(self) -> None:
        return None

    async def rollback(self) -> None:
        return None


def _override_db_with(app: FastAPI, session_class: type) -> None:
    """Wire a fake session class into the get_request_db dependency."""

    async def fake_get_request_db():  # noqa: ANN202
        yield session_class()

    app.dependency_overrides[get_request_db] = fake_get_request_db


def test_live_returns_envelope(client: TestClient) -> None:
    response = client.get("/health/live")
    assert response.status_code == 200

    body = response.json()
    assert body["status_code"] == 200
    assert body["method"] == "GET"
    assert body["path"] == "/health/live"
    assert body["message"] == "OK"

    data = body["data"]
    assert data["status"] == "ok"
    assert data["environment"] == "dev"
    assert isinstance(data["uptime_seconds"], float)
    assert data["uptime_seconds"] >= 0
    # Time should look like an ISO string with offset, not a raw datetime.
    assert "T" in data["time"]
    assert data["time"].endswith("+00:00")


def test_ready_db_ok(app: FastAPI, client: TestClient) -> None:
    _override_db_with(app, _OkSession)

    response = client.get("/health/ready")
    assert response.status_code == 200

    body = response.json()
    assert body["data"]["database"] == "ok"
    assert body["data"]["status"] == "ok"


def test_ready_db_unreachable_503(app: FastAPI, client: TestClient) -> None:
    _override_db_with(app, _BrokenSession)

    response = client.get("/health/ready")
    assert response.status_code == 503

    body = response.json()
    assert body["status_code"] == 503
    assert body["error"]["code"] == "DATABASE_UNREACHABLE"
    assert body["message"] == "Database health probe failed"


def test_request_id_round_trips(client: TestClient) -> None:
    """Client-supplied X-Request-Id is echoed back; absent → server generates one."""
    # Client supplies an id → it's reflected back.
    response = client.get("/health/live", headers={"X-Request-Id": "test-123"})
    assert response.headers.get("X-Request-Id") == "test-123"

    # No header → server generates a non-empty id.
    response = client.get("/health/live")
    generated = response.headers.get("X-Request-Id", "")
    assert generated != ""
    assert generated != "-"


@pytest.mark.parametrize(
    "path,expected_status",
    [
        ("/api/v1/health/live", 404),   # health is root-mounted, not under /api/v1
        ("/api/v1/health/ready", 404),
    ],
)
def test_health_is_not_under_api_v1(
    client: TestClient, path: str, expected_status: int
) -> None:
    response = client.get(path)
    assert response.status_code == expected_status
