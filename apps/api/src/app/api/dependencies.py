from collections.abc import Awaitable, Callable
from typing import Annotated

from fastapi import Depends, Request
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from loguru import logger
from redis.asyncio import Redis
from redis.exceptions import RedisError
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import Settings, get_settings
from app.core.exceptions import TooManyRequestsError, UnauthorizedError
from app.infrastructure.database import get_db_session
from app.infrastructure.models.user import User
from app.infrastructure.rate_limiter import RedisRateLimiter
from app.infrastructure.redis import get_redis_client
from app.infrastructure.repositories.catalog_cache import CatalogCache
from app.infrastructure.repositories.library import LibraryRepository
from app.infrastructure.repositories.movie import MovieRepository
from app.infrastructure.repositories.recommendation import RecommendationRepository
from app.infrastructure.repositories.recommendation_cache import RecommendationCache
from app.infrastructure.repositories.stats import StatsRepository
from app.infrastructure.repositories.stats_cache import StatsCache
from app.infrastructure.repositories.token_store import RefreshTokenStore
from app.infrastructure.repositories.user import UserRepository
from app.infrastructure.tmdb.client import TMDBClient
from app.services.auth import AuthService
from app.services.catalog import CatalogService
from app.services.library import LibraryService
from app.services.recommendations import RecommendationService
from app.services.stats import StatsService

SettingsDep = Annotated[Settings, Depends(get_settings)]
DBSessionDep = Annotated[AsyncSession, Depends(get_db_session)]
RedisDep = Annotated[Redis, Depends(get_redis_client)]

_bearer_scheme = HTTPBearer(auto_error=False)


def get_auth_service(
    session: DBSessionDep,
    redis: RedisDep,
    settings: SettingsDep,
) -> AuthService:
    """Assemble AuthService with request-scoped DB and shared Redis client"""
    return AuthService(
        session=session,
        user_repo=UserRepository(session),
        token_store=RefreshTokenStore(redis),
        settings=settings,
    )


AuthServiceDep = Annotated[AuthService, Depends(get_auth_service)]


async def get_current_user(
    credentials: Annotated[HTTPAuthorizationCredentials | None, Depends(_bearer_scheme)],
    auth_service: AuthServiceDep,
) -> User:
    """Extract Bearer access token from Authorization header and return active User"""
    if credentials is None or not credentials.credentials:
        raise UnauthorizedError("Authorization credentials were not provided")
    return await auth_service.get_current_user(access_token=credentials.credentials)


CurrentUserDep = Annotated[User, Depends(get_current_user)]


def _extract_client_ip(request: Request) -> str:
    """Resolve client IP from the direct TCP peer"""
    return request.client.host if request.client else "unknown"


def rate_limit(
    *,
    scope: str,
    limit: int,
    window_seconds: int,
) -> Callable[[Request, RedisDep], Awaitable[None]]:
    """Build a FastAPI dependency enforcing an atomic Redis sliding-window rate limit"""

    async def _enforce_rate_limit(
        request: Request,
        redis: RedisDep,
    ) -> None:
        """Enforce a rate limit on the request"""
        limiter = RedisRateLimiter(redis)
        client_ip = _extract_client_ip(request)

        try:
            result = await limiter.check(
                scope=scope,
                identifier=client_ip,
                limit=limit,
                window_seconds=window_seconds,
            )
        except RedisError as exc:
            logger.warning("Rate limiter bypassed because Redis is unavailable: {}", exc)
            return

        if not result.allowed:
            raise TooManyRequestsError(
                "Too many requests. Please try again later.",
                headers={
                    "Retry-After": str(result.retry_after_seconds),
                    "X-RateLimit-Limit": str(result.limit),
                    "X-RateLimit-Remaining": "0",
                },
            )

        request.state.rate_limit_headers = {
            "X-RateLimit-Limit": str(result.limit),
            "X-RateLimit-Remaining": str(result.remaining),
        }

    return _enforce_rate_limit


def get_tmdb_client(request: Request) -> TMDBClient:
    """Provide TMDBClient backed by the application-wide pooled httpx.AsyncClient"""
    return TMDBClient(request.app.state.tmdb_http_client)


TMDBClientDep = Annotated[TMDBClient, Depends(get_tmdb_client)]


def get_catalog_service(
    session: DBSessionDep,
    redis: RedisDep,
    tmdb_client: TMDBClientDep,
) -> CatalogService:
    """Assemble CatalogService with DB repository, Redis cache, and pooled TMDB client"""
    return CatalogService(
        session=session,
        movie_repo=MovieRepository(session),
        cache=CatalogCache(redis),
        tmdb_client=tmdb_client,
    )


CatalogServiceDep = Annotated[CatalogService, Depends(get_catalog_service)]


def get_library_service(
    session: DBSessionDep,
    redis: RedisDep,
    catalog_service: CatalogServiceDep,
) -> LibraryService:
    """Assemble LibraryService sharing the request-scoped DB session with CatalogService"""
    return LibraryService(
        session=session,
        library_repo=LibraryRepository(session),
        catalog_service=catalog_service,
        stats_cache=StatsCache(redis),
        recommendation_cache=RecommendationCache(redis),
    )


LibraryServiceDep = Annotated[LibraryService, Depends(get_library_service)]


def get_stats_service(
    session: DBSessionDep,
    redis: RedisDep,
) -> StatsService:
    """Assemble StatsService with analytical repository and Redis cache"""
    return StatsService(
        stats_repo=StatsRepository(session),
        stats_cache=StatsCache(redis),
    )


StatsServiceDep = Annotated[StatsService, Depends(get_stats_service)]


def get_recommendation_service(
    session: DBSessionDep,
    redis: RedisDep,
    catalog_service: CatalogServiceDep,
    tmdb_client: TMDBClientDep,
) -> RecommendationService:
    """Assemble RecommendationService with taste repository, cache, and dependencies"""
    return RecommendationService(
        recommendation_repo=RecommendationRepository(session),
        recommendation_cache=RecommendationCache(redis),
        catalog_service=catalog_service,
        tmdb_client=tmdb_client,
    )


RecommendationServiceDep = Annotated[RecommendationService, Depends(get_recommendation_service)]
