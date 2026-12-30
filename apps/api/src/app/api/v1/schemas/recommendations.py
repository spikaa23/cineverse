from pydantic import BaseModel, Field

from app.api.v1.schemas.movies import MovieSummaryResponse
from app.services.recommendations import (
    RecommendationsResultData,
    RecommendationStrategy,
    RecommendedMovieData,
)


class RecommendedMovieResponse(BaseModel):
    """Recommended movie card enriched with match percentage and matched genre labels"""

    movie: MovieSummaryResponse
    match_score: int | None = Field(
        default=None,
        ge=0,
        le=100,
        description="Personalized match percentage (0..100), null for trending fallback",
    )
    matched_genres: list[str] = Field(
        default_factory=list,
        description="Human-readable names of user's preferred genres present in this movie",
    )

    @classmethod
    def from_domain(cls, data: RecommendedMovieData) -> RecommendedMovieResponse:
        """Map domain RecommendedMovieData into the public API response"""
        return cls(
            movie=MovieSummaryResponse.from_tmdb(data.movie),
            match_score=data.match_score,
            matched_genres=data.matched_genres,
        )


class RecommendationsResponse(BaseModel):
    """Response envelope for GET /api/v1/recommendations"""

    strategy: RecommendationStrategy = Field(
        description="Active strategy: 'content_based' or 'trending_fallback'"
    )
    based_on_genres: list[str] = Field(
        default_factory=list,
        description="Top preferred genres that drove the personalized recommendations",
    )
    items: list[RecommendedMovieResponse]

    @classmethod
    def from_domain(cls, data: RecommendationsResultData) -> RecommendationsResponse:
        """Map domain RecommendationsResultData into the public API response"""
        return cls(
            strategy=data.strategy,
            based_on_genres=data.based_on_genres,
            items=[RecommendedMovieResponse.from_domain(item) for item in data.items],
        )
