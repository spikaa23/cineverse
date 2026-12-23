import asyncio
import sys
from collections.abc import AsyncGenerator, Callable

import pytest
from fastapi import FastAPI
from httpx import ASGITransport, AsyncClient
from redis.asyncio import Redis
from sqlalchemy import pool
from sqlalchemy.ext.asyncio import AsyncSession, create_async_engine

from app.core.config import get_settings
from app.infrastructure.database import get_db_session
from app.infrastructure.redis import get_redis_client
from app.main import create_app

if sys.platform == "win32":

    def pytest_asyncio_loop_factories() -> dict[str, Callable[[], asyncio.AbstractEventLoop]]:
        """Use SelectorEventLoop on Windows so psycopg 3 async connections work"""
        return {"selector": asyncio.SelectorEventLoop}


@pytest.fixture
def app() -> FastAPI:
    """Create a fresh FastAPI application instance for each test"""
    return create_app()


@pytest.fixture
async def client(app: FastAPI) -> AsyncGenerator[AsyncClient]:
    """Provide an async HTTP client bound directly to the ASGI app in memory"""
    transport = ASGITransport(app=app)
    async with AsyncClient(transport=transport, base_url="http://testserver") as ac:
        yield ac


@pytest.fixture
async def db_session() -> AsyncGenerator[AsyncSession]:
    """Provide an isolated PostgreSQL session rolled back via SAVEPOINT after each test"""
    settings = get_settings()
    test_engine = create_async_engine(settings.db_url, poolclass=pool.NullPool)

    async with test_engine.connect() as connection:
        outer_tx = await connection.begin()
        session = AsyncSession(
            bind=connection,
            expire_on_commit=False,
            join_transaction_mode="create_savepoint",
        )
        try:
            yield session
        finally:
            await session.close()
            await outer_tx.rollback()

    await test_engine.dispose()


@pytest.fixture
async def test_redis() -> AsyncGenerator[Redis]:
    """Provide a Redis client scoped to a single test and clean up auth keys afterwards"""
    settings = get_settings()
    client_redis = Redis.from_url(settings.redis_url, decode_responses=True)
    try:
        yield client_redis
    finally:
        keys = [key async for key in client_redis.scan_iter(match="auth:refresh:*")]
        if keys:
            await client_redis.delete(*keys)
        await client_redis.aclose()


@pytest.fixture
async def integration_client(
    app: FastAPI,
    db_session: AsyncSession,
    test_redis: Redis,
) -> AsyncGenerator[AsyncClient]:
    """Provide an HTTP client wired to isolated PostgreSQL and Redis test instances"""

    async def override_db() -> AsyncGenerator[AsyncSession]:
        yield db_session

    app.dependency_overrides[get_db_session] = override_db
    app.dependency_overrides[get_redis_client] = lambda: test_redis

    transport = ASGITransport(app=app)
    async with AsyncClient(transport=transport, base_url="http://testserver") as ac:
        yield ac

    app.dependency_overrides.clear()
