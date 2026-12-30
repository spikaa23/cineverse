import random
from typing import TypeVar
from uuid import UUID

from loguru import logger
from pydantic import TypeAdapter, ValidationError
from redis.asyncio import Redis
from redis.exceptions import RedisError

TData = TypeVar("TData")


class RecommendationCache:
    """Redis Cache-Aside store for personalized movie recommendations"""

    def __init__(self, redis: Redis) -> None:
        self._redis = redis

    @staticmethod
    def _build_key(user_id: UUID) -> str:
        """Construct a Redis key for storing recommendations for a specific user"""
        return f"recommendations:user:{user_id}"

    async def get(self, user_id: UUID, adapter: TypeAdapter[TData]) -> TData | None:
        """Retrieve cached recommendations for a user, returning None if not found or on error"""
        key = self._build_key(user_id)
        try:
            raw = await self._redis.get(key)
        except RedisError as exc:
            logger.warning("Recommendations cache read bypassed due to Redis error: {}", exc)
            return None

        if raw is None:
            return None

        try:
            return adapter.validate_json(raw)
        except ValidationError as exc:
            logger.warning("Corrupted recommendation cache entry for {}: {}", key, exc)
            return None

    async def set(
        self,
        user_id: UUID,
        value: TData,
        adapter: TypeAdapter[TData],
        *,
        ttl_seconds: int,
    ) -> None:
        """Serialize and store recommendations for a user in Redis with a specified TTL"""
        key = self._build_key(user_id)
        payload = adapter.dump_json(value).decode("utf-8")
        jitter = random.randint(0, max(1, ttl_seconds // 10))
        effective_ttl = ttl_seconds + jitter

        try:
            await self._redis.set(key, payload, ex=effective_ttl)
        except RedisError as exc:
            logger.warning("Recommendation cache write bypassed due to Redis error: {}", exc)

    async def invalidate(self, user_id: UUID) -> None:
        """Delete cached recommendations for a user, ignoring errors"""
        key = self._build_key(user_id)
        try:
            await self._redis.delete(key)
        except RedisError as exc:
            logger.warning("Recommendation cache invalidation bypassed due to Redis error: {}", exc)
