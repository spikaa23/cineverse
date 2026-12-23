from typing import Annotated

from fastapi import Depends
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from redis.asyncio import Redis
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import Settings, get_settings
from app.core.exceptions import UnauthorizedError
from app.infrastructure.database import get_db_session
from app.infrastructure.models.user import User
from app.infrastructure.redis import get_redis_client
from app.infrastructure.repositories.token_store import RefreshTokenStore
from app.infrastructure.repositories.user import UserRepository
from app.services.auth import AuthService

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
