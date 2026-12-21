from collections.abc import AsyncGenerator

from fastapi import FastAPI
from httpx import AsyncClient

from app.core.config import get_settings
from app.core.exceptions import NotFoundError
from app.infrastructure.database import get_db_session
from app.infrastructure.redis import get_redis_client


class _HealthySessionStub:
    async def execute(self, _statement: object) -> None:
        return None


class _HealthyRedisStub:
    async def ping(self) -> bool:
        return True


class _FailingRedisStub:
    async def ping(self) -> bool:
        raise ConnectionError("Redis unavailable")


async def test_readiness_check_returns_ready(app: FastAPI, client: AsyncClient) -> None:
    """Verify /health/ready returns 200 when both PostgreSQL and Redis respond."""
    settings = get_settings()

    async def override_db() -> AsyncGenerator[_HealthySessionStub]:
        yield _HealthySessionStub()

    app.dependency_overrides[get_db_session] = override_db
    app.dependency_overrides[get_redis_client] = lambda: _HealthyRedisStub()

    response = await client.get(f"{settings.api_v1_prefix}/health/ready")

    assert response.status_code == 200
    assert response.json() == {"status": "ready", "postgres": "ok", "redis": "ok"}


async def test_readiness_check_returns_503_when_redis_fails(
    app: FastAPI, client: AsyncClient
) -> None:
    """Verify /health/ready returns 503 degraded when a backing service fails."""
    settings = get_settings()

    async def override_db() -> AsyncGenerator[_HealthySessionStub]:
        yield _HealthySessionStub()

    app.dependency_overrides[get_db_session] = override_db
    app.dependency_overrides[get_redis_client] = lambda: _FailingRedisStub()

    response = await client.get(f"{settings.api_v1_prefix}/health/ready")

    assert response.status_code == 503
    assert response.json() == {"status": "degraded", "postgres": "ok", "redis": "error"}


async def test_domain_error_returns_unified_json(app: FastAPI, client: AsyncClient) -> None:
    """Verify AppError subclasses are translated into the unified ErrorResponse format."""

    @app.get("/_test/not-found")
    async def _raise_not_found() -> None:
        raise NotFoundError("Movie not found", details={"movie_id": "123"})

    response = await client.get("/_test/not-found", headers={"X-Request-ID": "err-trace-1"})

    assert response.status_code == 404
    assert response.json() == {
        "error": {
            "code": "not_found",
            "message": "Movie not found",
            "request_id": "err-trace-1",
            "details": {"movie_id": "123"},
        }
    }


async def test_validation_error_returns_unified_json(app: FastAPI, client: AsyncClient) -> None:
    """Verify 422 RequestValidationError is translated into the unified format."""

    @app.get("/_test/items/{item_id}")
    async def _get_item(item_id: int) -> dict[str, int]:
        return {"item_id": item_id}

    response = await client.get("/_test/items/not-an-int")

    assert response.status_code == 422
    body = response.json()
    assert body["error"]["code"] == "validation_error"
    assert body["error"]["message"] == "Request validation failed"
    assert body["error"]["details"][0]["field"] == "path.item_id"


async def test_health_check_returns_ok_and_context_headers(client: AsyncClient) -> None:
    """Verify /health returns service metadata and middleware tracing headers."""
    settings = get_settings()

    response = await client.get(f"{settings.api_v1_prefix}/health")

    assert response.status_code == 200
    assert response.json() == {
        "status": "ok",
        "service": settings.app_name,
        "version": settings.app_version,
        "environment": settings.environment,
    }
    assert "X-Request-ID" in response.headers
    assert response.headers["X-Process-Time"].endswith("ms")


async def test_health_check_preserves_incoming_request_id(client: AsyncClient) -> None:
    """Verify middleware reuses client-provided X-Request-ID header."""
    settings = get_settings()
    custom_id = "test-trace-id-123"

    response = await client.get(
        f"{settings.api_v1_prefix}/health",
        headers={"X-Request-ID": custom_id},
    )

    assert response.status_code == 200
    assert response.headers["X-Request-ID"] == custom_id
