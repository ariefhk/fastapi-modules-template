"""Tests for the Idempotency-Key middleware.

These tests run against the FastAPI app's *middleware chain* but stub the
DB layer at ``open_background_db_session`` so we don't need a live Postgres. Coverage:

  * Header absent on POST       → middleware passes through, no caching
  * Header on GET               → middleware passes through (GET is
                                  already idempotent by HTTP)
  * Header + cache MISS         → handler runs, response captured + stored
  * Header + cache HIT same     → cached response replayed verbatim,
                                  ``X-Idempotent-Replay: true`` header
  * Header + cache CONFLICT     → 409 IDEMPOTENCY_KEY_CONFLICT envelope
  * 5xx responses               → not cached (no row stored)
"""

import contextlib
from datetime import timedelta
from typing import Any

import pytest
from commons.date import now_utc
from databases.session import get_request_db
from fastapi import FastAPI
from fastapi.testclient import TestClient
from modules.idempotency import middleware as idempotency_middleware
from modules.idempotency.model import IdempotencyKey


# --- helpers ---------------------------------------------------------------


class _FakeRepo:
    """In-memory stand-in for IdempotencyRepository."""

    def __init__(self, store: dict[str, IdempotencyKey]) -> None:
        self._store = store

    async def get(self, key: str) -> IdempotencyKey | None:
        return self._store.get(key)

    async def store(
        self,
        *,
        key: str,
        request_hash: str,
        response_status: int,
        response_headers: dict[str, Any],
        response_body: bytes,
        expires_at: Any,
    ) -> IdempotencyKey:
        row = IdempotencyKey(
            key=key,
            request_hash=request_hash,
            response_status=response_status,
            response_headers=response_headers,
            response_body=response_body,
            expires_at=expires_at,
        )
        self._store[key] = row
        return row

    async def delete_expired(self, *, now: Any) -> int:
        before = len(self._store)
        for k in list(self._store):
            if self._store[k].expires_at < now:
                del self._store[k]
        return before - len(self._store)


@pytest.fixture()
def fake_store(monkeypatch: pytest.MonkeyPatch) -> dict[str, IdempotencyKey]:
    """Patch the middleware's ``open_background_db_session()`` + repo to use an in-memory dict."""
    store: dict[str, IdempotencyKey] = {}

    @contextlib.asynccontextmanager
    async def _open_background_db_session():
        # Yield a sentinel — the middleware ignores it; only the repo
        # constructor sees it, and our patched repo doesn't read it.
        yield object()

    def _repo_factory(_session: Any) -> _FakeRepo:
        return _FakeRepo(store)

    monkeypatch.setattr(idempotency_middleware, "open_background_db_session", _open_background_db_session)
    monkeypatch.setattr(
        idempotency_middleware, "IdempotencyRepository", _repo_factory
    )
    return store


@pytest.fixture()
def app_with_post_endpoint(app: FastAPI) -> FastAPI:
    """Add an /echo POST endpoint we can hit to exercise the middleware."""
    counter = {"calls": 0}

    @app.post("/echo")
    async def echo(payload: dict) -> dict:
        counter["calls"] += 1
        return {"received": payload, "call": counter["calls"]}

    # Override get_request_db so the endpoint dependency-injection pipeline doesn't
    # try to talk to a real DB. The /echo handler doesn't actually use it.
    class _NoOpSession:
        async def execute(self, _s: Any) -> None:
            return None

        async def commit(self) -> None:
            return None

        async def rollback(self) -> None:
            return None

    async def _fake_db():
        yield _NoOpSession()

    app.dependency_overrides[get_request_db] = _fake_db
    app.state.test_counter = counter
    return app


# --- tests ----------------------------------------------------------------


def test_no_header_passes_through(
    client: TestClient,
    app_with_post_endpoint: FastAPI,
    fake_store: dict[str, IdempotencyKey],
) -> None:
    """No Idempotency-Key → middleware does nothing, store stays empty."""
    response = client.post("/echo", json={"x": 1})
    assert response.status_code == 200
    assert response.json()["call"] == 1
    assert response.headers.get("X-Idempotent-Replay") is None
    assert len(fake_store) == 0


def test_get_with_header_passes_through(
    client: TestClient,
    fake_store: dict[str, IdempotencyKey],
) -> None:
    """GET is idempotent already — header is ignored, no cache row created."""
    response = client.get(
        "/health/live", headers={"Idempotency-Key": "should-be-ignored"}
    )
    assert response.status_code == 200
    assert response.headers.get("X-Idempotent-Replay") is None
    assert len(fake_store) == 0


def test_cache_miss_stores_response(
    client: TestClient,
    app_with_post_endpoint: FastAPI,
    fake_store: dict[str, IdempotencyKey],
) -> None:
    response = client.post(
        "/echo",
        json={"x": 1},
        headers={"Idempotency-Key": "miss-key"},
    )
    assert response.status_code == 200
    assert response.headers.get("X-Idempotent-Replay") is None
    # First call → handler ran → counter == 1; row was stored.
    assert response.json()["call"] == 1
    assert "miss-key" in fake_store
    assert fake_store["miss-key"].response_status == 200


def test_cache_hit_replays(
    client: TestClient,
    app_with_post_endpoint: FastAPI,
    fake_store: dict[str, IdempotencyKey],
) -> None:
    # Use explicit bytes via ``content=`` so the body the test sends and
    # the body we hash for the seed row are byte-identical. ``json=`` would
    # round-trip through httpx's serialiser and the bytes would differ
    # subtly from what we'd hand-write here.
    request_body = b'{"x":1}'
    cached_body = b'{"received":{"x":1},"call":99}'

    fake_store["hit-key"] = IdempotencyKey(
        key="hit-key",
        request_hash=idempotency_middleware.compute_request_hash(
            method="POST", path="/echo", query_string="", body=request_body,
        ),
        response_status=200,
        response_headers={"content-type": "application/json"},
        response_body=cached_body,
        expires_at=now_utc() + timedelta(hours=1),
    )

    response = client.post(
        "/echo",
        content=request_body,
        headers={
            "Content-Type": "application/json",
            "Idempotency-Key": "hit-key",
        },
    )
    assert response.status_code == 200
    assert response.headers["X-Idempotent-Replay"] == "true"
    # Cached body was replayed verbatim — call=99 from the seed, NOT a fresh
    # call from the handler.
    assert response.json()["call"] == 99


def test_cache_conflict_returns_409(
    client: TestClient,
    app_with_post_endpoint: FastAPI,
    fake_store: dict[str, IdempotencyKey],
) -> None:
    """Same key, DIFFERENT body → 409 envelope, handler not called."""
    fake_store["conflict-key"] = IdempotencyKey(
        key="conflict-key",
        request_hash="some-other-fingerprint-from-the-original-request",
        response_status=200,
        response_headers={},
        response_body=b'{"original": true}',
        expires_at=now_utc() + timedelta(hours=1),
    )

    counter_before = client.app.state.test_counter["calls"]  # type: ignore[attr-defined]

    response = client.post(
        "/echo",
        content=b'{"x":1,"different":"body"}',
        headers={
            "Content-Type": "application/json",
            "Idempotency-Key": "conflict-key",
        },
    )
    assert response.status_code == 409
    body = response.json()
    assert body["error"]["code"] == "IDEMPOTENCY_KEY_CONFLICT"

    # Handler must not have been invoked.
    counter_after = client.app.state.test_counter["calls"]  # type: ignore[attr-defined]
    assert counter_after == counter_before


def test_5xx_not_cached(
    app: FastAPI,
    client: TestClient,
    fake_store: dict[str, IdempotencyKey],
) -> None:
    """Server errors are NOT cached — a retry should re-attempt."""

    @app.post("/boom")
    async def boom() -> dict:
        raise ValueError("intentional 500")

    response = client.post(
        "/boom",
        headers={"Idempotency-Key": "boom-key"},
    )
    # The global handler maps the uncaught ValueError to a 500 envelope.
    assert response.status_code == 500
    assert "boom-key" not in fake_store
