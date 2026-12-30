from dataclasses import dataclass
from enum import StrEnum
from typing import Final
from uuid import UUID

from pydantic import TypeAdapter

from app.infrastructure.repositories.recommendation import RecommendationRepository
from app.infrastructure.repositories.recommendation_cache import RecommendationCache
from app.infrastructure.tmdb.client import TMDBClient
from app.infrastructure.tmdb.schemas import TMDBMovieSummaryDTO
from app.services.catalog import CatalogService
from app.services.recommendation_scorer import RecommendationScorer, UserTasteProfile

RECOMMENDATIONS_CACHE_TTL_SECONDS: Final[int] = 30 * 60  # 30 minutes
DEFAULT_RECOMMENDATIONS_LIMIT: Final[int] = 10
MAX_DISCOVER_PAGES: Final[int] = 2


class RecommendationStrategy(StrEnum):
    """Enumeration of recommendation strategies for generating personalized movie suggestions"""

    CONTENT_BASED = "content_based"
    TRENDING_FALLBACK = "trending_fallback"


@dataclass(frozen=True, slots=True)
class RecommendedMovieData:
    """Data class representing a recommended movie with its associated metadata"""

    movie: TMDBMovieSummaryDTO
    match_score: int | None
    matched_genres: list[str]


@dataclass(frozen=True, slots=True)
class RecommendationsResultData:
    """Data class representing the result of a recommendation request"""

    strategy: RecommendationStrategy
    based_on_genres: list[str]
    items: list[RecommendedMovieData]


_RECOMMENDATION_ADAPTER: Final[TypeAdapter[RecommendationsResultData]] = TypeAdapter(
    RecommendationsResultData
)


class RecommendationService:
    """Orchestrates the generation and caching of personalized movie recommendations for users"""

    def __init__(
        self,
        *,
        recommendation_repo: RecommendationRepository,
        recommendation_cache: RecommendationCache,
        catalog_service: CatalogService,
        tmdb_client: TMDBClient,
        scorer: RecommendationScorer | None = None,
    ) -> None:
        self._repo = recommendation_repo
        self._cache = recommendation_cache
        self._catalog_service = catalog_service
        self._tmdb_client = tmdb_client
        self._scorer = scorer or RecommendationScorer()

    async def get_recommendations(
        self,
        *,
        user_id: UUID,
        limit: int = DEFAULT_RECOMMENDATIONS_LIMIT,
        language: str = "en-US",
    ) -> RecommendationsResultData:
        """Generate personalized movie recommendations for a user"""
        use_cache = limit == DEFAULT_RECOMMENDATIONS_LIMIT and language == "en-US"
        if use_cache:
            cached = await self._cache.get(user_id, _RECOMMENDATION_ADAPTER)
            if cached is not None:
                return cached

        signals = await self._repo.get_user_taste_signals(user_id=user_id)
        profile = self._scorer.build_taste_profile(signals)

        if not profile.top_genre_ids:
            result = await self._build_trending_fallback(
                exclude_tmdb_ids=profile.exclude_tmdb_ids,
                limit=limit,
                language=language,
            )
        else:
            result = await self._build_content_based(
                top_genre_ids=profile.top_genre_ids,
                profile=profile,
                limit=limit,
                language=language,
            )

        if use_cache:
            await self._cache.set(
                user_id,
                result,
                _RECOMMENDATION_ADAPTER,
                ttl_seconds=RECOMMENDATIONS_CACHE_TTL_SECONDS,
            )

        return result

    async def _build_content_based(
        self,
        *,
        top_genre_ids: tuple[int, ...],
        profile: UserTasteProfile,
        limit: int,
        language: str,
    ) -> RecommendationsResultData:
        """Fetch TMDB discover candidates, score, and resolve genre labels"""
        candidates: list[TMDBMovieSummaryDTO] = []
        unseen_count = 0

        for page in range(1, MAX_DISCOVER_PAGES + 1):
            response = await self._tmdb_client.discover_movies(
                with_genres=list(top_genre_ids),
                page=page,
                language=language,
            )
            candidates.extend(response.results)
            unseen_count += sum(
                1 for movie in response.results if movie.id not in profile.exclude_tmdb_ids
            )
            if unseen_count >= limit * 2 or page >= response.total_pages:
                break

        scored = self._scorer.score_and_rank(candidates, profile, limit=limit)
        if not scored:
            return await self._build_trending_fallback(
                exclude_tmdb_ids=profile.exclude_tmdb_ids,
                limit=limit,
                language=language,
            )

        genres = await self._catalog_service.get_genres(language=language)
        genre_names: dict[int, str] = {genre.id: genre.name for genre in genres}

        based_on_genres = [
            genre_names[genre_id] for genre_id in top_genre_ids if genre_id in genre_names
        ]
        items = [
            RecommendedMovieData(
                movie=item.movie,
                match_score=item.match_score,
                matched_genres=[
                    genre_names[genre_id]
                    for genre_id in item.matched_genre_ids
                    if genre_id in genre_names
                ],
            )
            for item in scored
        ]

        return RecommendationsResultData(
            strategy=RecommendationStrategy.CONTENT_BASED,
            based_on_genres=based_on_genres,
            items=items,
        )

    async def _build_trending_fallback(
        self,
        *,
        exclude_tmdb_ids: frozenset[int],
        limit: int,
        language: str,
    ) -> RecommendationsResultData:
        """Fetch weekly trending movies when taste signals are absent"""
        trending = await self._catalog_service.get_trending_movies(
            time_window="week",
            page=1,
            language=language,
        )
        seen_ids: set[int] = set()
        items: list[RecommendedMovieData] = []

        for movie in trending.results:
            if movie.id in exclude_tmdb_ids or movie.id in seen_ids:
                continue
            seen_ids.add(movie.id)

            items.append(
                RecommendedMovieData(
                    movie=movie,
                    match_score=None,
                    matched_genres=[],
                )
            )
            if len(items) >= limit:
                break

        return RecommendationsResultData(
            strategy=RecommendationStrategy.TRENDING_FALLBACK,
            based_on_genres=[],
            items=items,
        )
