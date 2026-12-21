from redis.asyncio import ConnectionPool, Redis

from app.core.config import get_settings


def create_redis_client() -> Redis:
    """Create async Redis client backed by a connection pool"""
    settings = get_settings()
    pool = ConnectionPool.from_url(
        settings.redis_url,
        max_connections=20,
        decode_responses=True,
        socket_connect_timeout=5,
        socket_timeout=5,
    )
    return Redis(connection_pool=pool)


redis_client: Redis = create_redis_client()


def get_redis_client() -> Redis:
    """Provide the shared async Redis client instance"""
    return redis_client
