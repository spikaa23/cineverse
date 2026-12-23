import asyncio
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from enum import StrEnum
from uuid import UUID, uuid4

import jwt
from pwdlib import PasswordHash

from app.core.config import Settings
from app.core.exceptions import UnauthorizedError


class TokenType(StrEnum):
    """Allowed JWT token categories preventing cross-use of refresh as access"""

    ACCESS = "access"
    REFRESH = "refresh"


@dataclass(frozen=True, slots=True)
class TokenPayload:
    """Validated claims extracted from a decoded JWT token"""

    subject: UUID
    token_id: UUID
    token_type: TokenType
    expires_at: datetime


_password_hasher = PasswordHash.recommended()

_DUMMY_PASSWORD_HASH: str = _password_hasher.hash("cineverse-dummy-password-for-timing")


async def hash_password(plain_password: str) -> str:
    """Hash a plain-text password using Argon2id in a worker thread"""
    return await asyncio.to_thread(_password_hasher.hash, plain_password)


async def verify_password(plain_password: str, hashed_password: str) -> bool:
    """Verify a plain-text password against an Argon2id hash without blocking the event loop"""
    return await asyncio.to_thread(_password_hasher.verify, plain_password, hashed_password)


async def verify_dummy_password(plain_password: str) -> None:
    """Run constant-cost Argon2id verification when a user is not found (anti-timing attacks)"""
    await asyncio.to_thread(_password_hasher.verify, plain_password, _DUMMY_PASSWORD_HASH)


def create_token(
    *,
    subject: UUID,
    token_type: TokenType,
    settings: Settings,
) -> tuple[str, TokenPayload]:
    """Create a signed JWT token and return both the encoded string and its payload"""
    now = datetime.now(UTC)
    ttl = (
        timedelta(minutes=settings.access_token_expire_minutes)
        if token_type is TokenType.ACCESS
        else timedelta(days=settings.refresh_token_expire_days)
    )
    expires_at = now + ttl
    token_id = uuid4()

    claims = {
        "sub": str(subject),
        "jti": str(token_id),
        "type": token_type.value,
        "iat": int(now.timestamp()),
        "exp": int(expires_at.timestamp()),
    }

    encoded = jwt.encode(
        claims,
        settings.jwt_secret_key.get_secret_value(),
        algorithm=settings.jwt_algorithm,
    )
    payload = TokenPayload(
        subject=subject,
        token_id=token_id,
        token_type=token_type,
        expires_at=expires_at,
    )

    return encoded, payload


def decode_token(
    token: str,
    *,
    expected_type: TokenType,
    settings: Settings,
) -> TokenPayload:
    """Decode and validate a JWT signature, expiration, and expected token type"""
    try:
        raw_claims = jwt.decode(
            token,
            settings.jwt_secret_key.get_secret_value(),
            algorithms=[settings.jwt_algorithm],
            options={"require": ["sub", "jti", "type", "iat", "exp"]},
        )
    except jwt.ExpiredSignatureError as exc:
        raise UnauthorizedError("Token has expired") from exc
    except jwt.InvalidTokenError as exc:
        raise UnauthorizedError("Invalid authentication token") from exc

    token_type_raw = raw_claims.get("type")
    if token_type_raw != expected_type.value:
        raise UnauthorizedError("Invalid token type")

    try:
        return TokenPayload(
            subject=UUID(raw_claims["sub"]),
            token_id=UUID(raw_claims["jti"]),
            token_type=expected_type,
            expires_at=datetime.fromtimestamp(int(raw_claims["exp"]), tz=UTC),
        )
    except (KeyError, ValueError, TypeError) as exc:
        raise UnauthorizedError("Malformed token payload") from exc
