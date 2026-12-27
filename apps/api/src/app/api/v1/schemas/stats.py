from decimal import Decimal

from pydantic import BaseModel, Field

from app.infrastructure.repositories.stats import GenreStatsData, OverviewStatsData
from app.services.stats import RatingBucketData, UserStatsData


class OverviewStatsResponse(BaseModel):
    """High-level aggregated counters for the user's library"""

    total_entries: int = Field(ge=0, description="Total movies in library")
    watched_count: int = Field(ge=0, description="Number of watched movies")
    watchlist_count: int = Field(ge=0, description="Number of movies planned to watch")
    favorites_count: int = Field(ge=0, description="Number of favorite movies")
    rated_count: int = Field(ge=0, description="Number of movies with a personal rating")
    average_rating: Decimal | None = Field(
        default=None,
        description="Mean personal rating rounded to 2 decimals (null if no ratings yet)",
    )
    total_watch_time_minutes: int = Field(
        ge=0,
        description="Total runtime of all watched movies in minutes",
    )
    total_watch_time_hours: float = Field(
        ge=0.0,
        description="Total watch time converted to hours (rounded to 1 decimal)",
    )

    @classmethod
    def from_domain(cls, data: OverviewStatsData) -> OverviewStatsResponse:
        return cls(
            total_entries=data.total_entries,
            watched_count=data.watched_count,
            watchlist_count=data.watchlist_count,
            favorites_count=data.favorites_count,
            rated_count=data.rated_count,
            average_rating=data.average_rating,
            total_watch_time_minutes=data.total_watch_time,
            total_watch_time_hours=round(data.total_watch_time / 60, 1),
        )


class GenreStatsResponse(BaseModel):
    """Genre breakdown item for the user's watched movies"""

    tmdb_id: int
    slug: str
    name: str
    movies_count: int = Field(ge=0)
    average_rating: Decimal | None = None

    @classmethod
    def from_domain(cls, data: GenreStatsData) -> GenreStatsResponse:
        return cls(
            tmdb_id=data.tmdb_id,
            slug=data.slug,
            name=data.name,
            movies_count=data.movies_count,
            average_rating=data.average_rating,
        )


class RatingBucketResponse(BaseModel):
    """Single bar of the 1..10 personal rating histogram"""

    rating: int = Field(ge=1, le=10)
    count: int = Field(ge=0)

    @classmethod
    def from_domain(cls, data: RatingBucketData) -> RatingBucketResponse:
        return cls(rating=data.rating, count=data.count)


class UserStatsResponse(BaseModel):
    """Complete aggregated analytics snapshot for a single user"""

    overview: OverviewStatsResponse
    top_genres: list[GenreStatsResponse]
    rating_distribution: list[RatingBucketResponse]

    @classmethod
    def from_domain(cls, data: UserStatsData) -> UserStatsResponse:
        """Convert from the domain model to the API response model"""
        return cls(
            overview=OverviewStatsResponse.from_domain(data.overview),
            top_genres=[GenreStatsResponse.from_domain(g) for g in data.top_genres],
            rating_distribution=[
                RatingBucketResponse.from_domain(r) for r in data.rating_distribution
            ],
        )
