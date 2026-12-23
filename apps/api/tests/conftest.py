import asyncio
import sys
from collections.abc import AsyncGenerator, Callable

import pytest
from fastapi import FastAPI
from httpx import ASGITransport, AsyncClient
from redis.asyncio import Redis
from sqlalchemy import pool, text
from sqlalchemy.engine import URL, make_url
from sqlalchemy.ext.asyncio import AsyncSession, create_async_engine

from app.core.config import get_settings
from app.infrastructure import models  # noqa: F401
from app.infrastructure.database import Base, get_db_session
from app.infrastructure.redis import get_redis_client
from app.main import create_app

TEST_REDIS_DB_INDEX = 1

if sys.platform == "win32":

    def pytest_asyncio_loop_factories() -> dict[str, Callable[[], asyncio.AbstractEventLoop]]:
        """Use SelectorEventLoop on Windows so psycopg 3 async connections work"""
        return {"selector": asyncio.SelectorEventLoop}


def _get_test_db_urls() -> tuple[URL, URL, str]:
    """Derive maintenance ('postgres') and isolated test database URLs from settings"""
    base_url = make_url(get_settings().db_url)
    if not base_url.database:
        raise ValueError("Database name must be configured in db_url")
    test_db_name = f"{base_url.database}_test"
    if not test_db_name.isidentifier():
        raise ValueError(f"Unsafe test database identifier: {test_db_name!r}")
    return base_url.set(database="postgres"), base_url.set(database=test_db_name), test_db_name


async def _prepare_test_database() -> None:
    """Create the isolated test database if missing and rebuild its schema"""
    admin_url, test_db_url, test_db_name = _get_test_db_urls()

    admin_engine = create_async_engine(
        admin_url,
        poolclass=pool.NullPool,
        isolation_level="AUTOCOMMIT",
    )
    try:
        async with admin_engine.connect() as conn:
            exists = await conn.scalar(
                text("SELECT 1 FROM pg_database WHERE datname = :db_name"),
                {"db_name": test_db_name},
            )
            if not exists:
                await conn.execute(text(f'CREATE DATABASE "{test_db_name}"'))
    finally:
        await admin_engine.dispose()

    test_engine = create_async_engine(test_db_url, poolclass=pool.NullPool)
    try:
        async with test_engine.begin() as conn:
            await conn.run_sync(Base.metadata.drop_all)
            await conn.run_sync(Base.metadata.create_all)
    finally:
        await test_engine.dispose()


@pytest.fixture(scope="session")
def test_db_url() -> URL:
    """Ensure the isolated test database exists and has a fresh schema once per test session"""
    if sys.platform == "win32":
        asyncio.run(_prepare_test_database(), loop_factory=asyncio.SelectorEventLoop)
    else:
        asyncio.run(_prepare_test_database())

    _, url, _ = _get_test_db_urls()
    return url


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
async def db_session(test_db_url: URL) -> AsyncGenerator[AsyncSession]:
    """Provide an isolated PostgreSQL session rolled back via SAVEPOINT after each test"""
    test_engine = create_async_engine(test_db_url, poolclass=pool.NullPool)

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
    """Provide an isolated Redis client on DB 1 and flush it after each test"""
    settings = get_settings()

    client_redis = Redis(
        host=settings.redis_host,
        port=settings.redis_port,
        db=TEST_REDIS_DB_INDEX,
        decode_responses=True,
    )
    try:
        yield client_redis
    finally:
        await client_redis.flushdb()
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
