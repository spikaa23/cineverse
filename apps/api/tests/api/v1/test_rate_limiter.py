from fastapi import FastAPI
from httpx import AsyncClient
from redis.exceptions import ConnectionError as RedisConnectionError

from app.core.config import get_settings
from app.infrastructure.redis import get_redis_client


async def test_login_rate_limit_blocks_sixth_attempt(
    integration_client: AsyncClient,
) -> None:
    """Verify /auth/login enforces 5 req/60s limit and returns 429 with Retry-After"""
    prefix = get_settings().api_v1_prefix
    payload = {"email": "nobody@cineverse.app", "password": "WrongPassword!"}

    for expected_remaining in (4, 3, 2, 1, 0):
        resp = await integration_client.post(f"{prefix}/auth/login", json=payload)
        assert resp.status_code == 401
        assert resp.headers["X-RateLimit-Limit"] == "5"
        assert resp.headers["X-RateLimit-Remaining"] == str(expected_remaining)

    blocked = await integration_client.post(f"{prefix}/auth/login", json=payload)

    assert blocked.status_code == 429
    assert blocked.json()["error"]["code"] == "rate_limit_exceeded"
    assert int(blocked.headers["Retry-After"]) >= 1
    assert blocked.headers["X-RateLimit-Remaining"] == "0"


async def test_rate_limit_scopes_are_independent(
    integration_client: AsyncClient,
) -> None:
    """Verify exhausting /auth/login quota does not block /auth/register"""
    prefix = get_settings().api_v1_prefix
    login_payload = {"email": "nobody@cineverse.app", "password": "WrongPassword!"}

    for _ in range(5):
        await integration_client.post(f"{prefix}/auth/login", json=login_payload)

    blocked_login = await integration_client.post(f"{prefix}/auth/login", json=login_payload)
    assert blocked_login.status_code == 429

    register_resp = await integration_client.post(
        f"{prefix}/auth/register",
        json={
            "email": "scope.test@cineverse.app",
            "username": "scope_tester",
            "password": "Str0ngPassword!2026",
        },
    )
    assert register_resp.status_code == 201
    assert register_resp.headers["X-RateLimit-Remaining"] == "4"


class _BrokenRedisStub:
    def register_script(self, _script: str) -> object:
        async def _fail(*_args: object, **_kwargs: object) -> None:
            raise RedisConnectionError("Redis down")

        return _fail


async def test_rate_limiter_fails_open_when_redis_is_unavailable(
    app: FastAPI,
    integration_client: AsyncClient,
) -> None:
    """Verify Redis outage does not crash rate-limited endpoints (fail-open strategy)"""
    prefix = get_settings().api_v1_prefix
    app.dependency_overrides[get_redis_client] = lambda: _BrokenRedisStub()

    resp = await integration_client.post(
        f"{prefix}/auth/login",
        json={"email": "nobody@cineverse.app", "password": "WrongPassword!"},
    )

    assert resp.status_code == 401
    assert "X-RateLimit-Limit" not in resp.headers
