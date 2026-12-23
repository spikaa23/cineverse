from dataclasses import dataclass
from uuid import UUID

from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import Settings
from app.core.exceptions import ConflictError, ForbiddenError, UnauthorizedError
from app.core.security import (
    TokenType,
    create_token,
    decode_token,
    hash_password,
    verify_dummy_password,
    verify_password,
)
from app.infrastructure.models.user import User
from app.infrastructure.repositories.token_store import RefreshTokenStore
from app.infrastructure.repositories.user import UserRepository


@dataclass(frozen=True, slots=True)
class AuthTokens:
    """Internal DTO carrying a freshly issued JWT access/refresh pair"""

    access_token: str
    refresh_token: str
    access_expires_in: int


@dataclass(frozen=True, slots=True)
class AuthResult:
    """Internal DTO returned after successful registration or login"""

    user: User
    tokens: AuthTokens


class AuthService:
    """Business logic for user registration, authentication, and token lifecycle"""

    def __init__(
        self,
        *,
        session: AsyncSession,
        user_repo: UserRepository,
        token_store: RefreshTokenStore,
        settings: Settings,
    ) -> None:
        self._session = session
        self._user_repo = user_repo
        self._token_store = token_store
        self._settings = settings

    async def register(
        self,
        *,
        email: str,
        password: str,
        username: str,
        display_name: str | None = None,
    ) -> AuthResult:
        """Register a new user account with profile and issue initial auth tokens"""
        normalized_email = email.strip().lower()
        normalized_username = username.strip().lower()
        resolved_display_name = (display_name or username).strip()

        if await self._user_repo.exists_by_email(normalized_email):
            raise ConflictError("Email is already registered")
        if await self._user_repo.exists_by_username(normalized_username):
            raise ConflictError("Username is already taken")

        password_hash = await hash_password(password)

        try:
            user = await self._user_repo.create(
                email=normalized_email,
                password_hash=password_hash,
                username=normalized_username,
                display_name=resolved_display_name,
            )
            await self._session.commit()
        except IntegrityError as exc:
            await self._session.rollback()
            raise ConflictError("Email or username is already in use") from exc

        tokens = await self._issue_tokens(user.id)
        return AuthResult(user=user, tokens=tokens)

    async def login(self, *, email: str, password: str) -> AuthResult:
        """Authenticate a user by email/password and issue a fresh token pair"""
        normalized_email = email.strip().lower()
        user = await self._user_repo.get_by_email(normalized_email)

        if user is None:
            await verify_dummy_password(password)
            raise UnauthorizedError("Invalid email or password")

        if not await verify_password(password, user.password_hash):
            raise UnauthorizedError("Invalid email or password")

        if not user.is_active:
            raise ForbiddenError("User account is deactivated")

        tokens = await self._issue_tokens(user.id)
        return AuthResult(user=user, tokens=tokens)

    async def refresh(self, *, refresh_token: str) -> AuthTokens:
        """Validate an active refresh token, rotate it in Redis, and issue a new pair"""
        payload = decode_token(
            refresh_token,
            expected_type=TokenType.REFRESH,
            settings=self._settings,
        )

        is_active = await self._token_store.is_active(
            user_id=payload.subject,
            token_id=payload.token_id,
        )
        if not is_active:
            raise UnauthorizedError("Refresh token has been revoked")

        await self._token_store.revoke(
            user_id=payload.subject,
            token_id=payload.token_id,
        )

        user = await self._user_repo.get_by_id(payload.subject)
        if user is None or not user.is_active:
            raise UnauthorizedError("User account is no longer active")

        return await self._issue_tokens(user.id)

    async def logout(self, *, refresh_token: str) -> None:
        """Revoke the provided refresh token in Redis"""
        try:
            payload = decode_token(
                refresh_token,
                expected_type=TokenType.REFRESH,
                settings=self._settings,
            )
        except UnauthorizedError:
            return

        await self._token_store.revoke(
            user_id=payload.subject,
            token_id=payload.token_id,
        )

    async def get_current_user(self, *, access_token: str) -> User:
        """Decode an access token and return the corresponding active User"""
        payload = decode_token(
            access_token,
            expected_type=TokenType.ACCESS,
            settings=self._settings,
        )

        user = await self._user_repo.get_by_id(payload.subject)
        if user is None:
            raise UnauthorizedError("User not found")
        if not user.is_active:
            raise ForbiddenError("User account is deactivated")

        return user

    async def _issue_tokens(self, user_id: UUID) -> AuthTokens:
        """Generate an access/refresh JWT pair and register the refresh jti in Redis"""
        access_token, _ = create_token(
            subject=user_id,
            token_type=TokenType.ACCESS,
            settings=self._settings,
        )
        refresh_token, refresh_payload = create_token(
            subject=user_id,
            token_type=TokenType.REFRESH,
            settings=self._settings,
        )

        await self._token_store.store(
            user_id=user_id,
            token_id=refresh_payload.token_id,
            expires_at=refresh_payload.expires_at,
        )

        return AuthTokens(
            access_token=access_token,
            refresh_token=refresh_token,
            access_expires_in=self._settings.access_token_expire_minutes * 60,
        )
