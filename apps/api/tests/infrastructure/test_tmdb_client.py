from decimal import Decimal

import httpx
import pytest

from app.core.exceptions import ExternalServiceError, NotFoundError
from app.infrastructure.tmdb.client import TMDBClient


def _make_client(handler: httpx.MockTransport) -> TMDBClient:
    """Create a TMDBClient wired to an in-memory MockTransport with zero-delay retries"""
    http_client = httpx.AsyncClient(
        base_url="https://api.themoviedb.org/3",
        headers={"Authorization": "Bearer test-token"},
        transport=handler,
    )
    return TMDBClient(
        http_client,
        max_retries=3,
        base_backoff_seconds=0.001,
        max_backoff_seconds=0.002,
    )


async def test_search_movies_parses_results_and_handles_empty_release_date() -> None:
    """Verify search_movies sends Bearer header and safely converts '' release_date to None"""

    def handler(request: httpx.Request) -> httpx.Response:
        assert request.headers["Authorization"] == "Bearer test-token"
        assert request.url.path == "/3/search/movie"
        assert request.url.params["query"] == "Interstellar"
        return httpx.Response(
            200,
            json={
                "page": 1,
                "total_pages": 1,
                "total_results": 2,
                "results": [
                    {
                        "id": 157336,
                        "title": "Interstellar",
                        "release_date": "2014-11-05",
                        "vote_average": 8.4,
                        "popularity": 120.5,
                        "genre_ids": [12, 18, 878],
                    },
                    {
                        "id": 999999,
                        "title": "Untitled Future Film",
                        "release_date": "",
                    },
                ],
            },
        )

    client = _make_client(httpx.MockTransport(handler))
    try:
        result = await client.search_movies(query="Interstellar")
    finally:
        await client._http.aclose()  # noqa: SLF001

    assert result.total_results == 2
    assert result.results[0].id == 157336
    assert result.results[0].vote_average == Decimal("8.4")
    assert result.results[1].release_date is None


async def test_client_retries_on_503_and_429_then_succeeds() -> None:
    """Verify transient 503 and 429 responses trigger retries before succeeding on attempt 3"""
    attempts = 0

    def handler(_request: httpx.Request) -> httpx.Response:
        nonlocal attempts
        attempts += 1
        if attempts == 1:
            return httpx.Response(503)
        if attempts == 2:
            return httpx.Response(429, headers={"Retry-After": "0.001"})
        return httpx.Response(
            200,
            json={"id": 157336, "title": "Interstellar", "runtime": 169, "genres": []},
        )

    client = _make_client(httpx.MockTransport(handler))
    try:
        movie = await client.get_movie_details(157336)
    finally:
        await client._http.aclose()  # noqa: SLF001

    assert attempts == 3
    assert movie.title == "Interstellar"
    assert movie.runtime == 169


async def test_client_translates_404_without_retrying() -> None:
    """Verify 404 Not Found raises NotFoundError immediately with zero retries"""
    attempts = 0

    def handler(_request: httpx.Request) -> httpx.Response:
        nonlocal attempts
        attempts += 1
        return httpx.Response(404, json={"status_message": "Not found"})

    client = _make_client(httpx.MockTransport(handler))
    try:
        with pytest.raises(NotFoundError):
            await client.get_movie_details(4040404)
    finally:
        await client._http.aclose()  # noqa: SLF001

    assert attempts == 1


async def test_client_raises_external_service_error_after_exhausting_timeouts() -> None:
    """Verify persistent network timeouts raise ExternalServiceError after max_retries"""
    attempts = 0

    def handler(request: httpx.Request) -> httpx.Response:
        nonlocal attempts
        attempts += 1
        raise httpx.ReadTimeout("Upstream timed out", request=request)

    client = _make_client(httpx.MockTransport(handler))
    try:
        with pytest.raises(ExternalServiceError):
            await client.get_movie_genres()
    finally:
        await client._http.aclose()  # noqa: SLF001

    assert attempts == 3


async def test_discover_movies() -> None:
    """Verify discover_movies returns expected results"""

    def handler(request: httpx.Request) -> httpx.Response:
        assert request.url.path == "/3/discover/movie"
        assert request.url.params["with_genres"] == "878|12"
        assert request.url.params["vote_count.gte"] == "150"
        assert request.url.params["sort_by"] == "popularity.desc"
        assert request.url.params["include_video"] == "false"
        return httpx.Response(
            200,
            json={
                "page": 1,
                "total_pages": 1,
                "total_results": 1,
                "results": [
                    {
                        "id": 438631,
                        "title": "Dune",
                        "release_date": "2021-09-15",
                        "vote_average": 7.8,
                        "popularity": 180.0,
                        "genre_ids": [878, 12],
                    }
                ],
            },
        )

    client = _make_client(httpx.MockTransport(handler))
    try:
        result = await client.discover_movies(with_genres=[878, 12], min_vote_count=150)
    finally:
        await client._http.aclose()  # noqa: SLF001

    assert result.total_results == 1
    assert result.results[0].id == 438631
    assert result.results[0].genre_ids == [878, 12]
