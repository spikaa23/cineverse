import hashlib
import random
from typing import TypeVar

from loguru import logger
from pydantic import BaseModel, ValidationError
from redis.asyncio import Redis
from redis.exceptions import RedisError

TModel = TypeVar("TModel", bound=BaseModel)


class CatalogCache:
    """Typed Redis Cache-Aside store for TMDB responses using pydantic_core JSON"""

    def __init__(self, redis: Redis) -> None:
        self._redis = redis

    @staticmethod
    def build_search_key(*, query: str, page: int, language: str) -> str:
        """Build a deterministic Redis key for a TMDB search query"""
        normalized = " ".join(query.strip().lower().split())
        digest = hashlib.sha256(normalized.encode("utf-8")).hexdigest()[:16]
        return f"catalog:search:{language}:{digest}:p{page}"

    @staticmethod
    def build_list_key(*, category: str, page: int, language: str) -> str:
        """Build a Redis key for popular or trending movie pages"""
        return f"catalog:{category}:{language}:p{page}"

    @staticmethod
    def build_movie_key(*, tmdb_id: int, language: str) -> str:
        """Build a Redis key for a single movie details payload"""
        return f"catalog:movie:{tmdb_id}:{language}"

    @staticmethod
    def build_genres_key(*, language: str) -> str:
        """Build a Redis key for the genres dictionary"""
        return f"catalog:genres:{language}"

    async def get(self, key: str, model_type: type[TModel]) -> TModel | None:
        """Read and validate a cached Pydantic model from Redis"""

        try:
            raw: bytes | str | None = await self._redis.get(key)
        except RedisError as exc:
            logger.warning("Catalog cache read bypassed due to Redis error: {}", exc)
            return None

        if raw is None:
            return None

        try:
            return model_type.model_validate_json(raw)
        except ValidationError as exc:
            logger.warning("Corrupted or stale cache entry for key {}: {}", key, exc)
            return None

    async def set(self, key: str, value: BaseModel, *, ttl_seconds: int) -> None:
        """Serializea a Pydantic model to JSON and store it in Redis with TTL jitter"""
        jitter = random.randint(0, max(1, ttl_seconds // 10))
        effective_ttl = ttl_seconds + jitter

        try:
            await self._redis.set(key, value.model_dump_json(), ex=effective_ttl)
        except RedisError as exc:
            logger.warning("Catalog cache write bypassed due to Redis error: {}", exc)
