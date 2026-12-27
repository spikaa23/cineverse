from typing import TypeVar
from uuid import UUID

from loguru import logger
from pydantic import TypeAdapter, ValidationError
from redis.asyncio import Redis
from redis.exceptions import RedisError

TData = TypeVar("TData")


class StatsCache:
    """Redis Cache-Aside store for per-user library statistics"""

    def __init__(self, redis: Redis) -> None:
        self._redis = redis

    @staticmethod
    def _build_key(user_id: UUID) -> str:
        """Build a namespaced Redis key scoped to a single user"""
        return f"stats:user:{user_id}"

    async def get(self, user_id: UUID, adapter: TypeAdapter[TData]) -> TData | None:
        """Fetch a cached value and deserialize it into the expected type"""
        key = self._build_key(user_id)
        try:
            raw = await self._redis.get(key)
        except RedisError as exc:
            logger.warning("Stats cache read bypassed due to Redis error: {}", exc)
            return None

        if raw is None:
            return None

        try:
            return adapter.validate_json(raw)
        except ValidationError as exc:
            logger.warning("Corrupted stats cache entry for {}: {}", key, exc)
            return None

    async def set(
        self,
        user_id: UUID,
        value: TData,
        adapter: TypeAdapter[TData],
        *,
        ttl_seconds: int,
    ) -> None:
        """Serialize a value and store it in the cache with a TTL"""
        key = self._build_key(user_id)
        payload = adapter.dump_json(value).decode("utf-8")
        try:
            await self._redis.set(key, payload, ex=ttl_seconds)
        except RedisError as exc:
            logger.warning("Stats cache write bypassed due to Redis error: {}", exc)

    async def invalidate(self, user_id: UUID) -> None:
        """Delete a cached value for a specific user"""
        key = self._build_key(user_id)
        try:
            await self._redis.delete(key)
        except RedisError as exc:
            logger.warning("Stats cache invalidation bypassed due to Redis error: {}", exc)
