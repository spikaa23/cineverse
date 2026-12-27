from dataclasses import dataclass
from typing import Final
from uuid import UUID

from pydantic import TypeAdapter

from app.infrastructure.repositories.stats import (
    GenreStatsData,
    OverviewStatsData,
    StatsRepository,
)
from app.infrastructure.repositories.stats_cache import StatsCache

STATS_CACHE_TTL_SECONDS: Final[int] = 5 * 60  # 5 minutes
DEFAULT_TOP_GENRES_LIMIT: Final[int] = 5


@dataclass(frozen=True, slots=True)
class RatingBucketData:
    """Single bar of the 1..10 personal rating histogram"""

    rating: int
    count: int


@dataclass(frozen=True, slots=True)
class UserStatsData:
    """Complete aggregated analytics snapshot for a single user"""

    overview: OverviewStatsData
    top_genres: list[GenreStatsData]
    rating_distribution: list[RatingBucketData]


_USER_STATS_ADAPTER: Final[TypeAdapter[UserStatsData]] = TypeAdapter(UserStatsData)


class StatsService:
    """Orchestrates user library statistics aggregation and caching"""

    def __init__(
        self,
        *,
        stats_repo: StatsRepository,
        stats_cache: StatsCache,
    ) -> None:
        self._stats_repo = stats_repo
        self._stats_cache = stats_cache

    async def get_user_stats(
        self,
        *,
        user_id: UUID,
        top_genres_limit: int = DEFAULT_TOP_GENRES_LIMIT,
    ) -> UserStatsData:
        """Return cached or freshly aggregated analytics for user_id"""
        use_cache = top_genres_limit == DEFAULT_TOP_GENRES_LIMIT
        if use_cache:
            cached = await self._stats_cache.get(user_id, _USER_STATS_ADAPTER)
            if cached is not None:
                return cached

        overview = await self._stats_repo.get_overview(user_id=user_id)
        top_genres = await self._stats_repo.get_top_genres(user_id=user_id, limit=top_genres_limit)
        raw_rating_counts = await self._stats_repo.get_rating_counts(user_id=user_id)

        rating_distribution = [
            RatingBucketData(rating=score, count=raw_rating_counts.get(score, 0))
            for score in range(1, 11)
        ]

        stats = UserStatsData(
            overview=overview,
            top_genres=top_genres,
            rating_distribution=rating_distribution,
        )

        if use_cache:
            await self._stats_cache.set(
                user_id,
                stats,
                _USER_STATS_ADAPTER,
                ttl_seconds=STATS_CACHE_TTL_SECONDS,
            )

        return stats
