from datetime import UTC, datetime, timedelta
from uuid import uuid4

import jwt
import pytest

from app.core.config import get_settings
from app.core.exceptions import UnauthorizedError
from app.core.security import (
    TokenType,
    create_token,
    decode_token,
    hash_password,
    verify_password,
)


async def test_password_hashing_and_verification() -> None:
    """Verify Argon2id produces salted hashes and validates passwords accurately"""
    plain = "SuperSecretPassword123!"

    hash_1 = await hash_password(plain)
    hash_2 = await hash_password(plain)

    assert hash_1 != plain
    assert hash_1 != hash_2
    assert hash_1.startswith("$argon2id$")

    assert await verify_password(plain, hash_1) is True
    assert await verify_password("WrongPassword123!", hash_1) is False


def test_create_and_decode_access_token() -> None:
    """Verify JWT access token round-trip preserves subject and token metadata"""
    settings = get_settings()
    user_id = uuid4()

    encoded, created_payload = create_token(
        subject=user_id,
        token_type=TokenType.ACCESS,
        settings=settings,
    )
    decoded = decode_token(encoded, expected_type=TokenType.ACCESS, settings=settings)

    assert decoded.subject == user_id
    assert decoded.token_id == created_payload.token_id
    assert decoded.token_type is TokenType.ACCESS


def test_decode_token_rejects_wrong_token_type() -> None:
    """Verify a refresh token cannot be used where an access token is expected"""
    settings = get_settings()
    refresh_token, _ = create_token(
        subject=uuid4(),
        token_type=TokenType.REFRESH,
        settings=settings,
    )

    with pytest.raises(UnauthorizedError, match="Invalid token type"):
        decode_token(refresh_token, expected_type=TokenType.ACCESS, settings=settings)


def test_decode_token_rejects_expired_token() -> None:
    """Verify expired JWT tokens raise UnauthorizedError"""
    settings = get_settings()
    expired_at = datetime.now(UTC) - timedelta(seconds=10)
    claims = {
        "sub": str(uuid4()),
        "jti": str(uuid4()),
        "type": TokenType.ACCESS.value,
        "iat": int((expired_at - timedelta(minutes=15)).timestamp()),
        "exp": int(expired_at.timestamp()),
    }
    expired_token = jwt.encode(
        claims,
        settings.jwt_secret_key.get_secret_value(),
        algorithm=settings.jwt_algorithm,
    )

    with pytest.raises(UnauthorizedError, match="Token has expired"):
        decode_token(expired_token, expected_type=TokenType.ACCESS, settings=settings)
