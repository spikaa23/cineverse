from typing import Literal

from sqlalchemy.ext.asyncio import AsyncSession

from app.infrastructure.models.movie import Movie
from app.infrastructure.repositories.catalog_cache import CatalogCache
from app.infrastructure.repositories.movie import MovieRepository
from app.infrastructure.tmdb.client import TMDBClient
from app.infrastructure.tmdb.schemas import (
    TMDBGenreDTO,
    TMDBGenreListResponse,
    TMDBMovieDetailsDTO,
    TMDBPaginatedMoviesResponse,
)

SEARCH_CACHE_TTL_SECONDS = 15 * 60  # 15 minutes
LIST_CACHE_TTL_SECONDS = 30 * 60  # 30 minutes
MOVIE_DETAILS_CACHE_TTL_SECONDS = 6 * 3600  # 6 hours
GENRES_CACHE_TTL_SECONDS = 24 * 3600  # 24 hours


class CatalogService:
    """Orchestrates TMDB fetching, Redis Cache-Aside, and PostgreSQL movie persistence"""

    def __init__(
        self,
        *,
        session: AsyncSession,
        movie_repo: MovieRepository,
        cache: CatalogCache,
        tmdb_client: TMDBClient,
    ) -> None:
        self._session = session
        self._movie_repo = movie_repo
        self._cache = cache
        self._tmdb = tmdb_client

    async def search_movies(
        self,
        *,
        query: str,
        page: int = 1,
        language: str = "en-US",
    ) -> TMDBPaginatedMoviesResponse:
        """Search movies via Cache-Aside in Redis backed by TMDB"""
        key = self._cache.build_search_key(query=query, page=page, language=language)
        cached = await self._cache.get(key, TMDBPaginatedMoviesResponse)
        if cached is not None:
            return cached

        result = await self._tmdb.search_movies(query=query, page=page, language=language)
        await self._cache.set(key, result, ttl_seconds=SEARCH_CACHE_TTL_SECONDS)
        return result

    async def get_popular_movies(
        self,
        *,
        page: int = 1,
        language: str = "en-US",
    ) -> TMDBPaginatedMoviesResponse:
        """Fetch popular movies via Cache-Aside in Redis backed by TMDB"""
        key = self._cache.build_list_key(category="popular", page=page, language=language)
        cached = await self._cache.get(key, TMDBPaginatedMoviesResponse)
        if cached is not None:
            return cached

        result = await self._tmdb.get_popular_movies(page=page, language=language)
        await self._cache.set(key, result, ttl_seconds=LIST_CACHE_TTL_SECONDS)
        return result

    async def get_trending_movies(
        self,
        *,
        time_window: Literal["day", "week"] = "week",
        page: int = 1,
        language: str = "en-US",
    ) -> TMDBPaginatedMoviesResponse:
        """Fetch trending movies for day/week via Cache-Aside in Redis backed by TMDB"""
        key = self._cache.build_list_key(
            category=f"trending:{time_window}", page=page, language=language
        )
        cached = await self._cache.get(key, TMDBPaginatedMoviesResponse)
        if cached is not None:
            return cached

        result = await self._tmdb.get_trending_movies(
            time_window=time_window, page=page, language=language
        )
        await self._cache.set(key, result, ttl_seconds=LIST_CACHE_TTL_SECONDS)
        return result

    async def get_genres(self, *, language: str = "en-US") -> list[TMDBGenreDTO]:
        """Return movie genres from Redis cache or sync them from TMDB into PostgreSQL"""
        key = self._cache.build_genres_key(language=language)
        cached = await self._cache.get(key, TMDBGenreListResponse)
        if cached is not None:
            return cached.genres

        genres = await self._tmdb.get_movie_genres(language=language)

        await self._movie_repo.upsert_genres(genres)
        await self._session.commit()

        await self._cache.set(
            key,
            TMDBGenreListResponse(genres=genres),
            ttl_seconds=GENRES_CACHE_TTL_SECONDS,
        )
        return genres

    async def get_movie_details(
        self,
        tmdb_id: int,
        *,
        language: str = "en-US",
    ) -> TMDBMovieDetailsDTO:
        """Return movie details via Cache-Aside; persist/refresh in PostgreSQL on cache miss"""
        key = self._cache.build_movie_key(tmdb_id=tmdb_id, language=language)
        cached = await self._cache.get(key, TMDBMovieDetailsDTO)
        if cached is not None:
            return cached

        details = await self._tmdb.get_movie_details(tmdb_id=tmdb_id, language=language)
        await self._movie_repo.upsert_movie_from_tmdb(details)
        await self._session.commit()

        await self._cache.set(key, details, ttl_seconds=MOVIE_DETAILS_CACHE_TTL_SECONDS)
        return details

    async def ensure_movie_exists(self, tmdb_id: int) -> Movie:
        """Return a locally persisted Movie row, fetching and upserting from TMDB if absent"""
        existing = await self._movie_repo.get_by_tmdb_id(tmdb_id)
        if existing is not None:
            return existing

        details = await self._tmdb.get_movie_details(tmdb_id)
        movie = await self._movie_repo.upsert_movie_from_tmdb(details)
        await self._session.commit()

        key = self._cache.build_movie_key(tmdb_id=tmdb_id, language="en-US")
        await self._cache.set(key, details, ttl_seconds=MOVIE_DETAILS_CACHE_TTL_SECONDS)
        return movie
