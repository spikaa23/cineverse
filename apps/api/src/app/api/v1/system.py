import asyncio
from typing import Literal

from fastapi import APIRouter, Response, status
from loguru import logger
from pydantic import BaseModel
from redis.asyncio import Redis
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.dependencies import DBSessionDep, RedisDep, SettingsDep

router = APIRouter(tags=["system"])


class HealthCheckResponse(BaseModel):
    """Schema for service liveness check response"""

    status: Literal["ok"]
    service: str
    version: str
    environment: str


class ReadinessCheckResponse(BaseModel):
    """Schema for service readiness check response including backing services"""

    status: Literal["ready", "degraded"]
    postgres: Literal["ok", "error"]
    redis: Literal["ok", "error"]


async def _check_postgres(session: AsyncSession) -> bool:
    """Execute a lightweight query to verify database connectivity"""
    try:
        await session.execute(text("SELECT 1"))
    except Exception as exc:
        logger.warning("PostgreSQL readiness check failed: {}", exc)
        return False
    return True


async def _check_redis(redis: Redis) -> bool:
    """Send PING command to verify Redis availability"""
    try:
        return bool(await redis.ping())
    except Exception as exc:
        logger.warning("Redis readiness check failed: {}", exc)
        return False


@router.get("/health", response_model=HealthCheckResponse)
async def health_check(settings: SettingsDep) -> HealthCheckResponse:
    """Health check endpoint to verify the API is running"""
    return HealthCheckResponse(
        status="ok",
        service=settings.app_name,
        version=settings.app_version,
        environment=settings.environment,
    )


@router.get(
    "/health/ready",
    response_model=ReadinessCheckResponse,
    responses={status.HTTP_503_SERVICE_UNAVAILABLE: {"model": ReadinessCheckResponse}},
)
async def readiness_check(
    response: Response,
    session: DBSessionDep,
    redis: RedisDep,
) -> ReadinessCheckResponse:
    """Verify live connectivity to PostgreSQL and Redis concurrently"""

    postgres_ok, redis_ok = await asyncio.gather(
        _check_postgres(session),
        _check_redis(redis),
    )

    if not (postgres_ok and redis_ok):
        response.status_code = status.HTTP_503_SERVICE_UNAVAILABLE

    return ReadinessCheckResponse(
        status="ready" if postgres_ok and redis_ok else "degraded",
        postgres="ok" if postgres_ok else "error",
        redis="ok" if redis_ok else "error",
    )
