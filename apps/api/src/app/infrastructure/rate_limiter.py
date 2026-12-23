import math
from dataclasses import dataclass
from typing import cast
from uuid import uuid4

from redis.asyncio import Redis

_SLIDING_WINDOW_LUA = """
local key = KEYS[1]
local window_ms = tonumber(ARGV[1])
local limit = tonumber(ARGV[2])
local member = ARGV[3]

local time_parts = redis.call('TIME')
local now_ms = tonumber(time_parts[1]) * 1000 + math.floor(tonumber(time_parts[2]) / 1000)

local window_start = now_ms - window_ms
redis.call('ZREMRANGEBYSCORE', key, '-inf', window_start)

local current_count = redis.call('ZCARD', key)

if current_count >= limit then
    local oldest = redis.call('ZRANGE', key, 0, 0, 'WITHSCORES')
    local retry_after_ms = window_ms
    if oldest[2] then
        retry_after_ms = math.max(1, tonumber(oldest[2]) + window_ms - now_ms)
    end
    return {0, 0, retry_after_ms}
end

redis.call('ZADD', key, now_ms, member)
redis.call('PEXPIRE', key, window_ms)

local remaining = limit - current_count - 1
return {1, remaining, 0}
"""


@dataclass(frozen=True, slots=True)
class RateLimitResult:
    """Outcome of a sliding-window rate-limit evaluation"""

    allowed: bool
    limit: int
    remaining: int
    retry_after_seconds: int


class RedisRateLimiter:
    """Atomic Redis Sliding Window Log rate limiter backed by a cached Lua script"""

    def __init__(self, redis: Redis) -> None:
        self._redis = redis
        self._script = redis.register_script(_SLIDING_WINDOW_LUA)

    async def check(
        self,
        *,
        scope: str,
        identifier: str,
        limit: int,
        window_seconds: int,
    ) -> RateLimitResult:
        """Evaluate and record a request attempt atomically in Redis"""
        key = f"ratelimit:{scope}:{identifier}"
        window_ms = window_seconds * 1000

        member = uuid4().hex

        raw_result = cast(
            list[int],
            await self._script(
                keys=[key],
                args=[window_ms, limit, member],
            ),
        )

        allowed = bool(raw_result[0])
        remaining = int(raw_result[1])
        retry_after_ms = int(raw_result[2])
        retry_after_seconds = math.ceil(retry_after_ms / 1000) if not allowed else 0

        return RateLimitResult(
            allowed=allowed,
            limit=limit,
            remaining=remaining,
            retry_after_seconds=retry_after_seconds,
        )
