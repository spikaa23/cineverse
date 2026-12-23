from datetime import UTC, datetime
from uuid import UUID

from redis.asyncio import Redis


class RefreshTokenStore:
    """Redis-blocked store for active refresh tokens with automatic expiration"""

    def __init__(self, redis: Redis) -> None:
        self._redis = redis

    @staticmethod
    def _build_key(user_id: UUID, token_id: UUID) -> str:
        """Build a namespaced Redis key for a refresh token"""
        return f"auth:refresh:{user_id}:{token_id}"

    async def store(self, *, user_id: UUID, token_id: UUID, expires_at: datetime) -> None:
        """Persist a refersh token identifier in Redis with an expiration time"""
        ttl_seconds = max(1, int((expires_at - datetime.now(UTC)).total_seconds()))
        key = self._build_key(user_id, token_id)
        await self._redis.set(key, "1", ex=ttl_seconds)

    async def is_active(self, *, user_id: UUID, token_id: UUID) -> bool:
        """Check if a refresh token is still active (not blocked/expired)"""
        key = self._build_key(user_id, token_id)
        return bool(await self._redis.exists(key))

    async def revoke(self, *, user_id: UUID, token_id: UUID) -> None:
        """Remove a refresh token by deleting its Redis key"""
        key = self._build_key(user_id, token_id)
        await self._redis.delete(key)
