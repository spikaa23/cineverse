import asyncio
import random
from typing import Literal, TypeVar

import httpx
from loguru import logger
from pydantic import BaseModel, ValidationError

from app.core.exceptions import ExternalServiceError, NotFoundError
from app.infrastructure.tmdb.schemas import (
    TMDBGenreDTO,
    TMDBGenreListResponse,
    TMDBMovieDetailsDTO,
    TMDBPaginatedMoviesResponse,
)

TModel = TypeVar("TModel", bound=BaseModel)

_RETRYABLE_STATUS_CODES = frozenset({429, 500, 502, 503, 504})


class TMDBClient:
    """Resilient async HTTP client for TMDB v3 API with connection pooling and retries"""

    def __init__(
        self,
        http_client: httpx.AsyncClient,
        *,
        max_retries: int = 3,
        base_backoff_seconds: float = 0.5,
        max_backoff_seconds: float = 8.0,
    ) -> None:
        self._http = http_client
        self._max_retries = max_retries
        self._base_backoff = base_backoff_seconds
        self._max_backoff = max_backoff_seconds

    @classmethod
    def create_http_client(
        cls,
        *,
        bearer_token: str,
        base_url: str,
        timeout_seconds: float,
    ) -> httpx.AsyncClient:
        """Build a configured httpx.AsyncClient with pooling and explicit timeouts"""
        return httpx.AsyncClient(
            base_url=base_url.rstrip("/"),
            headers={
                "Authorization": f"Bearer {bearer_token}",
                "Accept": "application/json",
            },
            timeout=httpx.Timeout(
                connect=5.0,
                read=timeout_seconds,
                write=5.0,
                pool=5.0,
            ),
            limits=httpx.Limits(
                max_connections=50,
                max_keepalive_connections=20,
                keepalive_expiry=30.0,
            ),
        )

    def _compute_backoff(self, attempt: int, retry_after_header: str | None = None) -> float:
        """Compute Full Jitter exponential backoff, honoring Retry-After if present"""
        if retry_after_header:
            try:
                parsed = float(retry_after_header)
                if parsed > 0:
                    return min(parsed, self._max_backoff)
            except ValueError:
                pass

        cap = min(self._max_backoff, self._base_backoff * (2**attempt))
        return random.uniform(0.0, cap)

    async def _get(
        self,
        path: str,
        response_model: type[TModel],
        *,
        params: dict[str, str | int | bool] | None = None,
    ) -> TModel:
        """Execute a GET request with retries on transient failures and Pydantic validation"""
        last_error: Exception | None = None

        for attempt in range(self._max_retries):
            try:
                response = await self._http.get(path, params=params)
            except (httpx.TimeoutException, httpx.NetworkError) as exc:
                last_error = exc
                if attempt == self._max_retries - 1:
                    break
                delay = self._compute_backoff(attempt)
                logger.warning(
                    "TMDB network error on {} (attempt {}/{}): {}. Retrying in {:.2f}s",
                    path,
                    attempt + 1,
                    self._max_retries,
                    exc,
                    delay,
                )
                await asyncio.sleep(delay)
                continue

            if response.status_code == 200:
                try:
                    return response_model.model_validate(response.json())
                except (ValueError, ValidationError) as exc:
                    logger.error("Failed to parse TMDB response for {}: {}", path, exc)
                    raise ExternalServiceError("Received malformed response from TMDB") from exc

            if response.status_code == 404:
                raise NotFoundError("Requested movie resource was not found on TMDB")

            if response.status_code in _RETRYABLE_STATUS_CODES:
                if attempt == self._max_retries - 1:
                    raise ExternalServiceError(
                        f"TMDB upstream service returned {response.status_code} after retries"
                    )
                delay = self._compute_backoff(attempt, response.headers.get("Retry-After"))
                logger.warning(
                    "TMDB returned {} on {} (attempt {}/{}). Retrying in {:.2f}s",
                    response.status_code,
                    path,
                    attempt + 1,
                    self._max_retries,
                    delay,
                )
                await asyncio.sleep(delay)
                continue

            logger.error("TMDB non-retryable error {} on {}", response.status_code, path)
            raise ExternalServiceError("Failed to communicate with TMDB catalog service")

        logger.error(
            "TMDB request {} failed after {} attempts: {}", path, self._max_retries, last_error
        )
        raise ExternalServiceError(
            "TMDB catalog service is temporarily unavailable"
        ) from last_error

    async def search_movies(
        self,
        *,
        query: str,
        page: int = 1,
        language: str = "en-US",
        include_adult: bool = False,
    ) -> TMDBPaginatedMoviesResponse:
        """Search movies by title on TMDB"""
        return await self._get(
            "/search/movie",
            TMDBPaginatedMoviesResponse,
            params={
                "query": query,
                "page": page,
                "language": language,
                "include_adult": include_adult,
            },
        )

    async def get_movie_details(
        self,
        tmdb_id: int,
        *,
        language: str = "en-US",
    ) -> TMDBMovieDetailsDTO:
        """Fetch full movie details including genres and runtime by TMDB ID"""
        return await self._get(
            f"/movie/{tmdb_id}",
            TMDBMovieDetailsDTO,
            params={"language": language},
        )

    async def get_trending_movies(
        self,
        *,
        time_window: Literal["day", "week"] = "week",
        page: int = 1,
        language: str = "en-US",
    ) -> TMDBPaginatedMoviesResponse:
        """Fetch trending movies for the specified time window"""
        return await self._get(
            f"/trending/movie/{time_window}",
            TMDBPaginatedMoviesResponse,
            params={"page": page, "language": language},
        )

    async def get_popular_movies(
        self,
        *,
        page: int = 1,
        language: str = "en-US",
    ) -> TMDBPaginatedMoviesResponse:
        """Fetch currently popular movies on TMDB"""
        return await self._get(
            "/movie/popular",
            TMDBPaginatedMoviesResponse,
            params={"page": page, "language": language},
        )

    async def get_movie_genres(self, *, language: str = "en-US") -> list[TMDBGenreDTO]:
        """Fetch the official TMDB movie genres dictionary"""
        response = await self._get(
            "/genre/movie/list",
            TMDBGenreListResponse,
            params={"language": language},
        )
        return response.genres

    async def discover_movies(
        self,
        *,
        with_genres: list[int] | None = None,
        sort_by: Literal["popularity.desc", "vote_average.desc"] = "popularity.desc",
        min_vote_count: int = 100,
        page: int = 1,
        language: str = "en-US",
        include_adult: bool = False,
    ) -> TMDBPaginatedMoviesResponse:
        """Discover candidate movies on TMDB based on genres, popularity, and vote count"""
        params: dict[str, str | int | bool] = {
            "sort_by": sort_by,
            "vote_count.gte": min_vote_count,
            "page": page,
            "language": language,
            "include_adult": include_adult,
            "include_video": False,
        }
        if with_genres:
            params["with_genres"] = "|".join(str(genre_id) for genre_id in with_genres)

        return await self._get(
            "/discover/movie",
            TMDBPaginatedMoviesResponse,
            params=params,
        )
