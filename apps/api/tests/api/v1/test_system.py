from httpx import AsyncClient

from app.core.config import get_settings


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
