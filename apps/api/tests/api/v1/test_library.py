from uuid import uuid4

import httpx
from fastapi import FastAPI
from httpx import AsyncClient

from app.api.dependencies import get_tmdb_client
from app.core.config import get_settings
from app.infrastructure.tmdb.client import TMDBClient

_SAMPLE_MOVIES: dict[int, dict[str, object]] = {
    157336: {
        "id": 157336,
        "title": "Interstellar",
        "overview": "Explorers travel through a wormhole.",
        "release_date": "2014-11-05",
        "runtime": 169,
        "poster_path": "/interstellar.jpg",
        "backdrop_path": "/interstellar_bg.jpg",
        "original_language": "en",
        "vote_average": 8.4,
        "popularity": 150.0,
        "genres": [{"id": 878, "name": "Science Fiction"}],
    },
    27205: {
        "id": 27205,
        "title": "Inception",
        "overview": "Dream heist.",
        "release_date": "2010-07-16",
        "runtime": 148,
        "poster_path": "/inception.jpg",
        "vote_average": 8.3,
        "popularity": 140.0,
        "genres": [{"id": 28, "name": "Action"}, {"id": 878, "name": "Science Fiction"}],
    },
    155: {
        "id": 155,
        "title": "The Dark Knight",
        "release_date": "2008-07-18",
        "runtime": 152,
        "poster_path": "/tdk.jpg",
        "vote_average": 8.5,
        "popularity": 160.0,
        "genres": [{"id": 28, "name": "Action"}],
    },
}


def _build_mock_tmdb() -> tuple[TMDBClient, httpx.AsyncClient]:
    """Create a TMDBClient serving predefined movies from memory"""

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


async def _register_user_headers(client: AsyncClient, tag: str) -> dict[str, str]:
    """Register a fresh user and return their Bearer Authorization header"""
    prefix = get_settings().api_prefix
    suffix = uuid4().hex[:8]
    resp = await client.post(
        f"{prefix}/auth/register",
        json={
            "email": f"{tag}.{suffix}@cineverse.app",
            "username": f"{tag}_{suffix}",
            "password": "Str0ngPassword!2027",
        },
    )
    assert resp.status_code == 201
    token = resp.json()["tokens"]["access_token"]
    return {"Authorization": f"Bearer {token}"}


async def test_library_requires_authentication(integration_client: AsyncClient) -> None:
    """Verify unauthenticated requests to /library return unified 401."""
    prefix = get_settings().api_prefix
    resp = await integration_client.get(f"{prefix}/library")

    assert resp.status_code == 401
    assert resp.json()["error"]["code"] == "unauthorized"


async def test_add_get_and_delete_library_entry_lifecycle(
    app: FastAPI,
    integration_client: AsyncClient,
) -> None:
    """Verify adding a TMDB movie persists it, prevents duplicates (409), and deletes cleanly."""
    prefix = get_settings().api_prefix
    headers = await _register_user_headers(integration_client, "lib")
    tmdb_client, http_client = _build_mock_tmdb()
    app.dependency_overrides[get_tmdb_client] = lambda: tmdb_client

    try:
        created = await integration_client.post(
            f"{prefix}/library",
            headers=headers,
            json={
                "tmdb_id": 157336,
                "status": "watched",
                "is_favorite": True,
                "personal_rating": 10,
                "note": "  Masterpiece  ",
            },
        )
        assert created.status_code == 201
        body = created.json()
        entry_id = body["id"]
        assert body["status"] == "watched"
        assert body["is_favorite"] is True
        assert body["personal_rating"] == 10
        assert body["watched_at"] is not None
        assert body["note"] == "Masterpiece"
        assert body["movie"]["tmdb_id"] == 157336
        assert body["movie"]["poster_url"] == "https://image.tmdb.org/t/p/w500/interstellar.jpg"
        assert [g["slug"] for g in body["movie"]["genres"]] == ["science-fiction"]

        duplicate = await integration_client.post(
            f"{prefix}/library",
            headers=headers,
            json={"tmdb_id": 157336},
        )
        assert duplicate.status_code == 409
        assert duplicate.json()["error"]["code"] == "conflict"

        fetched = await integration_client.get(f"{prefix}/library/{entry_id}", headers=headers)
        assert fetched.status_code == 200
        assert fetched.json()["id"] == entry_id

        deleted = await integration_client.delete(f"{prefix}/library/{entry_id}", headers=headers)
        assert deleted.status_code == 204

        after_delete = await integration_client.get(f"{prefix}/library/{entry_id}", headers=headers)
        assert after_delete.status_code == 404
    finally:
        await http_client.aclose()


async def test_patch_semantics_distinguishes_omitted_fields_from_explicit_null(
    app: FastAPI,
    integration_client: AsyncClient,
) -> None:
    """Verify PATCH updates only sent fields, clears nullable fields, and resets on watchlist"""
    prefix = get_settings().api_prefix
    headers = await _register_user_headers(integration_client, "patch")
    tmdb_client, http_client = _build_mock_tmdb()
    app.dependency_overrides[get_tmdb_client] = lambda: tmdb_client

    try:
        created = await integration_client.post(
            f"{prefix}/library",
            headers=headers,
            json={
                "tmdb_id": 157336,
                "status": "watched",
                "personal_rating": 9,
                "note": "Initial note",
            },
        )
        entry_id = created.json()["id"]

        patch_fav = await integration_client.patch(
            f"{prefix}/library/{entry_id}",
            headers=headers,
            json={"is_favorite": True},
        )
        assert patch_fav.status_code == 200
        assert patch_fav.json()["is_favorite"] is True
        assert patch_fav.json()["personal_rating"] == 9
        assert patch_fav.json()["note"] == "Initial note"

        clear_rating = await integration_client.patch(
            f"{prefix}/library/{entry_id}",
            headers=headers,
            json={"personal_rating": None},
        )
        assert clear_rating.status_code == 200
        assert clear_rating.json()["personal_rating"] is None
        assert clear_rating.json()["status"] == "watched"

        await integration_client.patch(
            f"{prefix}/library/{entry_id}",
            headers=headers,
            json={"personal_rating": 8},
        )
        revert = await integration_client.patch(
            f"{prefix}/library/{entry_id}",
            headers=headers,
            json={"status": "watchlist"},
        )
        assert revert.status_code == 200
        assert revert.json()["status"] == "watchlist"
        assert revert.json()["personal_rating"] is None
        assert revert.json()["watched_at"] is None

        null_status = await integration_client.patch(
            f"{prefix}/library/{entry_id}",
            headers=headers,
            json={"status": None},
        )
        empty_patch = await integration_client.patch(
            f"{prefix}/library/{entry_id}",
            headers=headers,
            json={},
        )
        assert null_status.status_code == 422
        assert empty_patch.status_code == 422
    finally:
        await http_client.aclose()


async def test_rating_on_watchlist_entry_returns_400(
    app: FastAPI,
    integration_client: AsyncClient,
) -> None:
    """Verify domain invariant forbids setting personal_rating on watchlist items."""
    prefix = get_settings().api_prefix
    headers = await _register_user_headers(integration_client, "inv")
    tmdb_client, http_client = _build_mock_tmdb()
    app.dependency_overrides[get_tmdb_client] = lambda: tmdb_client

    try:
        resp = await integration_client.post(
            f"{prefix}/library",
            headers=headers,
            json={"tmdb_id": 157336, "status": "watchlist", "personal_rating": 7},
        )
        assert resp.status_code == 400
        assert resp.json()["error"]["code"] == "bad_request"
    finally:
        await http_client.aclose()


async def test_list_library_filters_sorts_with_nulls_last_and_paginates(
    app: FastAPI,
    integration_client: AsyncClient,
) -> None:
    """Verify filtering, NULLS LAST sorting by personal_rating, and pagination metadata."""
    prefix = get_settings().api_prefix
    headers = await _register_user_headers(integration_client, "page")
    tmdb_client, http_client = _build_mock_tmdb()
    app.dependency_overrides[get_tmdb_client] = lambda: tmdb_client

    try:
        await integration_client.post(
            f"{prefix}/library",
            headers=headers,
            json={"tmdb_id": 157336, "status": "watched", "personal_rating": 9},
        )
        await integration_client.post(
            f"{prefix}/library",
            headers=headers,
            json={"tmdb_id": 27205, "status": "watched", "personal_rating": None},
        )
        await integration_client.post(
            f"{prefix}/library",
            headers=headers,
            json={"tmdb_id": 155, "status": "watched", "personal_rating": 10, "is_favorite": True},
        )

        sorted_resp = await integration_client.get(
            f"{prefix}/library",
            headers=headers,
            params={"sort_by": "personal_rating", "sort_order": "desc", "page": 1, "page_size": 2},
        )
        assert sorted_resp.status_code == 200
        page1 = sorted_resp.json()
        assert page1["total"] == 3
        assert page1["total_pages"] == 2
        assert [item["personal_rating"] for item in page1["items"]] == [10, 9]

        page2_resp = await integration_client.get(
            f"{prefix}/library",
            headers=headers,
            params={"sort_by": "personal_rating", "sort_order": "desc", "page": 2, "page_size": 2},
        )
        assert [item["personal_rating"] for item in page2_resp.json()["items"]] == [None]

        fav_resp = await integration_client.get(
            f"{prefix}/library",
            headers=headers,
            params={"is_favorite": "true"},
        )
        assert fav_resp.json()["total"] == 1
        assert fav_resp.json()["items"][0]["movie"]["tmdb_id"] == 155
    finally:
        await http_client.aclose()


async def test_bola_protection_hides_other_users_entries_with_404(
    app: FastAPI,
    integration_client: AsyncClient,
) -> None:
    """Verify User B cannot read, modify, or delete User A's entry (returns 404, not 403)."""
    prefix = get_settings().api_prefix
    user_a_headers = await _register_user_headers(integration_client, "alice")
    user_b_headers = await _register_user_headers(integration_client, "bob")
    tmdb_client, http_client = _build_mock_tmdb()
    app.dependency_overrides[get_tmdb_client] = lambda: tmdb_client

    try:
        created = await integration_client.post(
            f"{prefix}/library",
            headers=user_a_headers,
            json={"tmdb_id": 157336, "status": "watched", "personal_rating": 10},
        )
        entry_id = created.json()["id"]

        get_resp = await integration_client.get(
            f"{prefix}/library/{entry_id}", headers=user_b_headers
        )
        patch_resp = await integration_client.patch(
            f"{prefix}/library/{entry_id}",
            headers=user_b_headers,
            json={"personal_rating": 1},
        )
        del_resp = await integration_client.delete(
            f"{prefix}/library/{entry_id}",
            headers=user_b_headers,
        )

        assert get_resp.status_code == 404
        assert patch_resp.status_code == 404
        assert del_resp.status_code == 404

        still_intact = await integration_client.get(
            f"{prefix}/library/{entry_id}",
            headers=user_a_headers,
        )
        assert still_intact.status_code == 200
        assert still_intact.json()["personal_rating"] == 10
    finally:
        await http_client.aclose()
