from uuid import uuid4

import httpx
from fastapi import FastAPI
from httpx import AsyncClient
from redis.asyncio import Redis

from app.api.dependencies import get_tmdb_client
from app.core.config import get_settings
from app.infrastructure.tmdb.client import TMDBClient

_SAMPLE_MOVIES: dict[int, dict[str, object]] = {
    157336: {
        "id": 157336,
        "title": "Interstellar",
        "release_date": "2014-11-05",
        "runtime": 169,
        "vote_average": 8.4,
        "genres": [
            {"id": 12, "name": "Adventure"},
            {"id": 878, "name": "Science Fiction"},
        ],
    },
    27205: {
        "id": 27205,
        "title": "Inception",
        "release_date": "2010-07-16",
        "runtime": 148,
        "vote_average": 8.3,
        "genres": [
            {"id": 28, "name": "Action"},
            {"id": 878, "name": "Science Fiction"},
        ],
    },
    693134: {
        "id": 693134,
        "title": "Dune: Part Two",
        "release_date": "2024-02-27",
        "runtime": 166,
        "vote_average": 8.2,
        "genres": [
            {"id": 878, "name": "Science Fiction"},
        ],
    },
}


def _build_mock_tmdb() -> tuple[TMDBClient, httpx.AsyncClient]:
    """Create a TMDBClient serving predefined movies for stats integration tests"""

    def handler(request: httpx.Request) -> httpx.Response:
        if request.url.path.startswith("/3/movie/"):
            tmdb_id = int(request.url.path.rsplit("/", maxsplit=1)[-1])
            movie = _SAMPLE_MOVIES.get(tmdb_id)
            if movie is not None:
                return httpx.Response(200, json=movie)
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
    """Register a fresh user and return (user_id, Authorization header)"""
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


async def test_stats_requires_auth_and_returns_zeros_for_empty_library(
    integration_client: AsyncClient,
) -> None:
    """Verify /stats returns 401 without token and zeroed metrics for a brand-new user"""
    prefix = get_settings().api_prefix

    unauth = await integration_client.get(f"{prefix}/stats")
    assert unauth.status_code == 401

    _, headers = await _register_user(integration_client, "empty_stats")
    resp = await integration_client.get(f"{prefix}/stats", headers=headers)

    assert resp.status_code == 200
    body = resp.json()
    assert body["overview"] == {
        "total_entries": 0,
        "watched_count": 0,
        "watchlist_count": 0,
        "favorites_count": 0,
        "rated_count": 0,
        "average_rating": None,
        "total_watch_time_minutes": 0,
        "total_watch_time_hours": 0.0,
    }
    assert body["top_genres"] == []
    assert len(body["rating_distribution"]) == 10
    assert all(bucket["count"] == 0 for bucket in body["rating_distribution"])


async def test_stats_aggregates_overview_genres_and_ratings_accurately(
    app: FastAPI,
    integration_client: AsyncClient,
) -> None:
    """Verify SQL FILTER aggregations, no fan-out on runtime, top genres, and rating histogram"""
    prefix = get_settings().api_prefix
    _, headers = await _register_user(integration_client, "agg")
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
            json={"tmdb_id": 27205, "status": "watched", "personal_rating": 8},
        )

        await integration_client.post(
            f"{prefix}/library",
            headers=headers,
            json={"tmdb_id": 693134, "status": "watchlist"},
        )

        resp = await integration_client.get(f"{prefix}/stats", headers=headers)
        assert resp.status_code == 200
        body = resp.json()

        assert body["overview"]["total_entries"] == 3
        assert body["overview"]["watched_count"] == 2
        assert body["overview"]["watchlist_count"] == 1
        assert body["overview"]["favorites_count"] == 1
        assert body["overview"]["rated_count"] == 2
        assert body["overview"]["average_rating"] == "9.00"
        assert body["overview"]["total_watch_time_minutes"] == 317
        assert body["overview"]["total_watch_time_hours"] == 5.3

        top_genres = body["top_genres"]
        assert top_genres[0]["slug"] == "science-fiction"
        assert top_genres[0]["movies_count"] == 2
        assert top_genres[0]["average_rating"] == "9.00"

        dist = {b["rating"]: b["count"] for b in body["rating_distribution"]}
        assert dist[8] == 1
        assert dist[10] == 1
        assert sum(dist.values()) == 2
    finally:
        await http_client.aclose()


async def test_stats_cache_is_populated_and_invalidated_on_library_mutations(
    app: FastAPI,
    integration_client: AsyncClient,
    test_redis: Redis,
) -> None:
    """Verify /stats writes to Redis and PATCH/DELETE in /library immediately invalidate it"""
    prefix = get_settings().api_prefix
    user_id, headers = await _register_user(integration_client, "cache")
    tmdb_client, http_client = _build_mock_tmdb()
    app.dependency_overrides[get_tmdb_client] = lambda: tmdb_client

    cache_key = f"stats:user:{user_id}"

    try:
        created = await integration_client.post(
            f"{prefix}/library",
            headers=headers,
            json={"tmdb_id": 157336, "status": "watched", "personal_rating": 8},
        )
        entry_id = created.json()["id"]

        first = await integration_client.get(f"{prefix}/stats", headers=headers)
        assert first.json()["overview"]["average_rating"] == "8.00"
        assert await test_redis.exists(cache_key) == 1

        patch_resp = await integration_client.patch(
            f"{prefix}/library/{entry_id}",
            headers=headers,
            json={"personal_rating": 10},
        )
        assert patch_resp.status_code == 200
        assert await test_redis.exists(cache_key) == 0

        second = await integration_client.get(f"{prefix}/stats", headers=headers)
        assert second.json()["overview"]["average_rating"] == "10.00"

        del_resp = await integration_client.delete(f"{prefix}/library/{entry_id}", headers=headers)
        assert del_resp.status_code == 204
        assert await test_redis.exists(cache_key) == 0

        after_delete = await integration_client.get(f"{prefix}/stats", headers=headers)
        assert after_delete.json()["overview"]["total_entries"] == 0
    finally:
        await http_client.aclose()


async def test_stats_are_strictly_isolated_between_users(
    app: FastAPI,
    integration_client: AsyncClient,
) -> None:
    """Verify User B's library entries never leak into User A's analytics"""
    prefix = get_settings().api_prefix
    _, alice_headers = await _register_user(integration_client, "stats_alice")
    _, bob_headers = await _register_user(integration_client, "stats_bob")
    tmdb_client, http_client = _build_mock_tmdb()
    app.dependency_overrides[get_tmdb_client] = lambda: tmdb_client

    try:
        await integration_client.post(
            f"{prefix}/library",
            headers=bob_headers,
            json={"tmdb_id": 157336, "status": "watched", "personal_rating": 10},
        )

        alice_stats = await integration_client.get(f"{prefix}/stats", headers=alice_headers)
        assert alice_stats.status_code == 200
        assert alice_stats.json()["overview"]["total_entries"] == 0
    finally:
        await http_client.aclose()
