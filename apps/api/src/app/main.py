from collections.abc import AsyncGenerator
from contextlib import asynccontextmanager

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware
from loguru import logger
from sqlalchemy import text

from app.api.error_handlers import register_exception_handlers
from app.api.middlewares import request_context_middleware
from app.api.v1 import api_v1_router
from app.core.config import get_settings
from app.core.logger import setup_logging
from app.infrastructure.database import engine
from app.infrastructure.redis import redis_client
from app.infrastructure.tmdb.client import TMDBClient


@asynccontextmanager
async def lifespan(app: FastAPI) -> AsyncGenerator[None]:
    """Manage application startup and graceful shutdown lifecycle"""
    settings = get_settings()
    logger.info(
        "Starting {} v{} in {} mode",
        settings.app_name,
        settings.app_version,
        settings.environment,
    )

    async with engine.connect() as conn:
        await conn.execute(text("SELECT 1"))
    logger.info("PostgreSQL connection verified successfully")

    await redis_client.ping()
    logger.info("Redis connection verified successfully")

    tmdb_http_client = TMDBClient.create_http_client(
        bearer_token=settings.tmdb_api_read_access_token.get_secret_value(),
        base_url=settings.tmdb_base_url,
        timeout_seconds=settings.tmdb_timeout_seconds,
    )

    app.state.tmdb_http_client = tmdb_http_client

    try:
        yield
    finally:
        await tmdb_http_client.aclose()
        await engine.dispose()
        await redis_client.aclose()
        logger.info("Database, Redis and HTTP pools closed. Shutting down {}", settings.app_name)
        await logger.complete()


def create_app() -> FastAPI:
    """Create and configure FastAPI application instance"""
    settings = get_settings()
    setup_logging(settings)

    app = FastAPI(
        title=settings.app_name,
        version=settings.app_version,
        openapi_url=f"{settings.api_prefix}/openapi.json",
        docs_url="/docs",
        redoc_url="/redoc",
        lifespan=lifespan,
    )

    register_exception_handlers(app)

    app.add_middleware(
        CORSMiddleware,
        allow_origins=settings.cors_origins,
        allow_credentials=True,
        allow_methods=["*"],
        allow_headers=["*"],
    )

    app.middleware("http")(request_context_middleware)

    app.include_router(api_v1_router, prefix=settings.api_prefix)

    return app


app = create_app()
