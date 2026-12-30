from uuid import uuid4

import httpx
from fastapi import FastAPI
from httpx import AsyncClient
from redis.asyncio import Redis

from app.api.dependencies import get_tmdb_client
from app.core.config import get_settings
from app.infrastructure.tmdb.client import TMDBClient

_MOVIES_BY_ID: dict[int, dict[str, object]] = {
    157336: {
        "id": 157336,
        "title": "Interstellar",
        "release_date": "2014-11-05",
        "runtime": 169,
        "poster_path": "/interstellar.jpg",
        "vote_average": 8.4,
        "popularity": 150.0,
        "genres": [
            {"id": 12, "name": "Adventure"},
            {"id": 878, "name": "Science Fiction"},
        ],
    },
    138843: {
        "id": 138843,
        "title": "The Conjuring",
        "release_date": "2013-07-19",
        "runtime": 112,
        "poster_path": "/conjuring.jpg",
        "vote_average": 7.5,
        "popularity": 90.0,
        "genres": [{"id": 27, "name": "Horror"}],
    },
}


def _build_mock_tmdb() -> tuple[TMDBClient, httpx.AsyncClient]:
    """Create a TMDBClient serving movie details, genres, discover, and trending responses"""

    def handler(request: httpx.Request) -> httpx.Response:
        path = request.url.path
        if path.startswith("/3/movie/"):
            tmdb_id = int(path.rsplit("/", maxsplit=1)[-1])
            movie = _MOVIES_BY_ID.get(tmdb_id)
            if movie is not None:
                return httpx.Response(200, json=movie)
            return httpx.Response(404, json={"status_message": "Not found"})

        if path == "/3/genre/movie/list":
            return httpx.Response(
                200,
                json={
                    "genres": [
                        {"id": 12, "name": "Adventure"},
                        {"id": 27, "name": "Horror"},
                        {"id": 878, "name": "Science Fiction"},
                    ]
                },
            )

        if path == "/3/discover/movie":
            return httpx.Response(
                200,
                json={
                    "page": 1,
                    "total_pages": 1,
                    "total_results": 4,
                    "results": [
                        {
                            "id": 157336,
                            "title": "Interstellar",
                            "poster_path": "/interstellar.jpg",
                            "vote_average": 8.4,
                            "popularity": 150.0,
                            "genre_ids": [12, 878],
                        },
                        {
                            "id": 348,
                            "title": "Alien",
                            "poster_path": "/alien.jpg",
                            "vote_average": 8.2,
                            "popularity": 130.0,
                            "genre_ids": [878, 27],
                        },
                        {
                            "id": 329865,
                            "title": "Arrival",
                            "poster_path": "/arrival.jpg",
                            "vote_average": 7.6,
                            "popularity": 110.0,
                            "genre_ids": [878],
                        },
                        {
                            "id": 438631,
                            "title": "Dune",
                            "poster_path": "/dune.jpg",
                            "vote_average": 7.8,
                            "popularity": 180.0,
                            "genre_ids": [12, 878],
                        },
                    ],
                },
            )

        if path == "/3/trending/movie/week":
            return httpx.Response(
                200,
                json={
                    "page": 1,
                    "total_pages": 1,
                    "total_results": 2,
                    "results": [
                        {
                            "id": 693134,
                            "title": "Dune: Part Two",
                            "poster_path": "/dune2.jpg",
                            "vote_average": 8.2,
                            "popularity": 250.0,
                            "genre_ids": [878, 12],
                        },
                        {
                            "id": 872585,
                            "title": "Oppenheimer",
                            "poster_path": "/oppenheimer.jpg",
                            "vote_average": 8.1,
                            "popularity": 220.0,
                            "genre_ids": [18, 36],
                        },
                    ],
                },
            )

        return httpx.Response(404, json={"status_message": "Not found"})

    http_client = httpx.AsyncClient(
        base_url="https://api.themoviedb.org/3",
        headers={"Authorization": "Bearer test-token"},
        transport=httpx.MockTransport(handler),
    )
    return (
        TMDBClient(
            http_client,
            max_retries=1,
            base_backoff_seconds=0.001,
            max_backoff_seconds=0.002,
        ),
        http_client,
    )


async def _register_user(client: AsyncClient, tag: str) -> tuple[str, dict[str, str]]:
    """Register a fresh user and return (user_id, Bearer Authorization header)"""
    prefix = get_settings().api_prefix
    suffix = uuid4().hex[:8]
    resp = await client.post(
        f"{prefix}/auth/register",
        json={
            "email": f"{tag}.{suffix}@cineverse.app",
            "username": f"{tag}_{suffix}",
            "password": "Str0ngPassword!2026",
        },
    )
    assert resp.status_code == 201
    body = resp.json()
    return body["user"]["id"], {"Authorization": f"Bearer {body['tokens']['access_token']}"}


async def test_recommendations_require_auth_and_use_trending_fallback_on_cold_start(
    app: FastAPI,
    integration_client: AsyncClient,
) -> None:
    """Verify 401 without token and trending_fallback strategy for a new user"""
    prefix = get_settings().api_prefix
    tmdb_client, http_client = _build_mock_tmdb()
    app.dependency_overrides[get_tmdb_client] = lambda: tmdb_client

    try:
        unauth = await integration_client.get(f"{prefix}/recommendations")
        assert unauth.status_code == 401

        _, headers = await _register_user(integration_client, "cold")
        resp = await integration_client.get(f"{prefix}/recommendations", headers=headers)
        assert resp.status_code == 200
        body = resp.json()
        assert body["strategy"] == "trending_fallback"
        assert body["based_on_genres"] == []
        assert [item["movie"]["tmdb_id"] for item in body["items"]] == [693134, 872585]
        assert all(item["match_score"] is None for item in body["items"])
    finally:
        await http_client.aclose()


async def test_recommendations_rank_personalized_candidates_and_exclude_library_movies(
    app: FastAPI,
    integration_client: AsyncClient,
) -> None:
    """Verify content-based ranking, negative genre penalty, exclusion, and explainability"""
    prefix = get_settings().api_prefix
    _, headers = await _register_user(integration_client, "rec")
    tmdb_client, http_client = _build_mock_tmdb()
    app.dependency_overrides[get_tmdb_client] = lambda: tmdb_client

    try:
        await integration_client.post(
            f"{prefix}/library",
            headers=headers,
            json={
                "tmdb_id": 157336,
                "status": "watched",
                "is_favorite": True,
                "personal_rating": 10,
            },
        )
        await integration_client.post(
            f"{prefix}/library",
            headers=headers,
            json={
                "tmdb_id": 138843,
                "status": "watched",
                "personal_rating": 2,
            },
        )

        resp = await integration_client.get(f"{prefix}/recommendations", headers=headers)
        assert resp.status_code == 200
        body = resp.json()

        assert body["strategy"] == "content_based"
        assert body["based_on_genres"] == ["Adventure", "Science Fiction"]
        assert [item["movie"]["title"] for item in body["items"]] == [
            "Dune",
            "Arrival",
            "Alien",
        ]
        assert [item["match_score"] for item in body["items"]] == [91, 81, 67]
        assert body["items"][0]["matched_genres"] == ["Adventure", "Science Fiction"]
        assert body["items"][0]["movie"]["poster_url"] == "https://image.tmdb.org/t/p/w500/dune.jpg"
    finally:
        await http_client.aclose()


async def test_recommendations_cache_is_populated_and_invalidated_on_library_mutation(
    app: FastAPI,
    integration_client: AsyncClient,
    test_redis: Redis,
) -> None:
    """Verify Redis cache is written on GET /recommendations and cleared on library writes"""
    prefix = get_settings().api_prefix
    user_id, headers = await _register_user(integration_client, "rec_cache")
    tmdb_client, http_client = _build_mock_tmdb()
    app.dependency_overrides[get_tmdb_client] = lambda: tmdb_client

    cache_key = f"recommendations:user:{user_id}"

    try:
        first = await integration_client.get(f"{prefix}/recommendations", headers=headers)
        assert first.json()["strategy"] == "trending_fallback"
        assert await test_redis.exists(cache_key) == 1

        created = await integration_client.post(
            f"{prefix}/library",
            headers=headers,
            json={"tmdb_id": 157336, "status": "watched", "personal_rating": 10},
        )
        assert created.status_code == 201
        assert await test_redis.exists(cache_key) == 0

        second = await integration_client.get(f"{prefix}/recommendations", headers=headers)
        assert second.json()["strategy"] == "content_based"
        assert await test_redis.exists(cache_key) == 1
    finally:
        await http_client.aclose()
