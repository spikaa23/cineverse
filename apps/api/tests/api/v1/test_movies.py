import httpx
from fastapi import FastAPI
from httpx import AsyncClient
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.dependencies import get_tmdb_client
from app.core.config import get_settings
from app.infrastructure.repositories.movie import MovieRepository
from app.infrastructure.tmdb.client import TMDBClient


def _build_mock_tmdb(handler: httpx.MockTransport) -> tuple[TMDBClient, httpx.AsyncClient]:
    """Create a TMDBClient backed by an in-memory MockTransport for integration tests"""
    http_client = httpx.AsyncClient(
        base_url="https://api.themoviedb.org/3",
        headers={"Authorization": "Bearer test-token"},
        transport=handler,
    )
    return (
        TMDBClient(
            http_client,
            max_retries=2,
            base_backoff_seconds=0.001,
            max_backoff_seconds=0.002,
        ),
        http_client,
    )


async def test_search_movies_uses_redis_cache_aside(
    app: FastAPI,
    integration_client: AsyncClient,
) -> None:
    """Verify /movies/search builds full poster URLs and serves subsequent calls from Redis"""
    prefix = get_settings().api_prefix
    tmdb_calls = 0

    def handler(_request: httpx.Request) -> httpx.Response:
        nonlocal tmdb_calls
        tmdb_calls += 1
        return httpx.Response(
            200,
            json={
                "page": 1,
                "total_pages": 1,
                "total_results": 1,
                "results": [
                    {
                        "id": 157336,
                        "title": "Interstellar",
                        "release_date": "2014-11-05",
                        "poster_path": "/gEU2QniE6E77NI6lCU6MxlNBvIx.jpg",
                        "backdrop_path": "/rAiYTfKGqDCRIIqo664sY9XZIvQ.jpg",
                        "vote_average": 8.4,
                        "genre_ids": [12, 18, 878],
                    }
                ],
            },
        )

    tmdb_client, http_client = _build_mock_tmdb(httpx.MockTransport(handler))
    app.dependency_overrides[get_tmdb_client] = lambda: tmdb_client

    try:
        first = await integration_client.get(
            f"{prefix}/movies/search",
            params={"query": "  Interstellar "},
        )
        second = await integration_client.get(
            f"{prefix}/movies/search",
            params={"query": "interstellar"},
        )
    finally:
        await http_client.aclose()

    assert first.status_code == 200
    assert second.status_code == 200
    assert tmdb_calls == 1

    movie = first.json()["results"][0]
    assert movie["tmdb_id"] == 157336
    assert movie["poster_url"] == "https://image.tmdb.org/t/p/w500/gEU2QniE6E77NI6lCU6MxlNBvIx.jpg"
    assert (
        movie["backdrop_url"] == "https://image.tmdb.org/t/p/w1280/rAiYTfKGqDCRIIqo664sY9XZIvQ.jpg"
    )


async def test_movie_details_upserts_postgres_and_caches_in_redis(
    app: FastAPI,
    integration_client: AsyncClient,
    db_session: AsyncSession,
) -> None:
    """Verify /movies/{tmdb_id} persists movie + genres to PostgreSQL and caches in Redis"""
    prefix = get_settings().api_prefix
    tmdb_calls = 0

    def handler(_request: httpx.Request) -> httpx.Response:
        nonlocal tmdb_calls
        tmdb_calls += 1
        return httpx.Response(
            200,
            json={
                "id": 157336,
                "title": "Interstellar",
                "overview": "A team of explorers travel through a wormhole in space.",
                "release_date": "2014-11-05",
                "runtime": 169,
                "poster_path": "/interstellar.jpg",
                "vote_average": 8.4,
                "popularity": 150.2,
                "genres": [
                    {"id": 12, "name": "Adventure"},
                    {"id": 878, "name": "Science Fiction"},
                ],
            },
        )

    tmdb_client, http_client = _build_mock_tmdb(httpx.MockTransport(handler))
    app.dependency_overrides[get_tmdb_client] = lambda: tmdb_client

    try:
        first = await integration_client.get(f"{prefix}/movies/157336")
        second = await integration_client.get(f"{prefix}/movies/157336")
    finally:
        await http_client.aclose()

    assert first.status_code == 200
    assert second.status_code == 200
    assert tmdb_calls == 1

    body = first.json()
    assert body["tmdb_id"] == 157336
    assert body["runtime"] == 169
    assert [g["name"] for g in body["genres"]] == ["Adventure", "Science Fiction"]

    persisted = await MovieRepository(db_session).get_by_tmdb_id(157336)
    assert persisted is not None
    assert persisted.title == "Interstellar"
    assert sorted(genre.slug for genre in persisted.genres) == ["adventure", "science-fiction"]


async def test_get_genres_syncs_postgres_and_returns_list(
    app: FastAPI,
    integration_client: AsyncClient,
    db_session: AsyncSession,
) -> None:
    """Verify /movies/genres syncs TMDB genres into PostgreSQL and serves cached list"""
    prefix = get_settings().api_prefix
    tmdb_calls = 0

    def handler(_request: httpx.Request) -> httpx.Response:
        nonlocal tmdb_calls
        tmdb_calls += 1
        return httpx.Response(
            200,
            json={
                "genres": [
                    {"id": 28, "name": "Action"},
                    {"id": 878, "name": "Science Fiction"},
                ]
            },
        )

    tmdb_client, http_client = _build_mock_tmdb(httpx.MockTransport(handler))
    app.dependency_overrides[get_tmdb_client] = lambda: tmdb_client

    try:
        first = await integration_client.get(f"{prefix}/movies/genres")
        second = await integration_client.get(f"{prefix}/movies/genres")
    finally:
        await http_client.aclose()

    assert first.status_code == 200
    assert second.status_code == 200
    assert tmdb_calls == 1
    assert first.json() == [
        {"tmdb_id": 28, "name": "Action"},
        {"tmdb_id": 878, "name": "Science Fiction"},
    ]

    persisted_genres = await MovieRepository(db_session).list_genres()
    assert [g.slug for g in persisted_genres] == ["action", "science-fiction"]


async def test_movie_details_translates_tmdb_404_to_unified_error(
    app: FastAPI,
    integration_client: AsyncClient,
) -> None:
    """Verify missing TMDB movie returns unified 404 JSON"""
    prefix = get_settings().api_prefix

    def handler(_request: httpx.Request) -> httpx.Response:
        return httpx.Response(404, json={"status_message": "Not found"})

    tmdb_client, http_client = _build_mock_tmdb(httpx.MockTransport(handler))
    app.dependency_overrides[get_tmdb_client] = lambda: tmdb_client

    try:
        resp = await integration_client.get(f"{prefix}/movies/99999999")
    finally:
        await http_client.aclose()

    assert resp.status_code == 404
    assert resp.json()["error"]["code"] == "not_found"


async def test_catalog_validates_page_and_language_query_params(
    app: FastAPI,
    integration_client: AsyncClient,
) -> None:
    """Verify invalid page (>500) or malformed language tag fails fast with 422"""
    prefix = get_settings().api_prefix

    def fail_if_called(_request: httpx.Request) -> httpx.Response:
        raise AssertionError("TMDB must not be called on 422 validation errors")

    tmdb_client, http_client = _build_mock_tmdb(httpx.MockTransport(fail_if_called))
    app.dependency_overrides[get_tmdb_client] = lambda: tmdb_client

    try:
        bad_page = await integration_client.get(f"{prefix}/movies/popular", params={"page": 501})
        bad_lang = await integration_client.get(
            f"{prefix}/movies/trending", params={"language": "english"}
        )
    finally:
        await http_client.aclose()

    assert bad_page.status_code == 422
    assert bad_page.json()["error"]["code"] == "validation_error"
    assert bad_lang.status_code == 422
    assert bad_lang.json()["error"]["code"] == "validation_error"
