from uuid import uuid4

from httpx import AsyncClient

from app.api.v1.auth import REFRESH_TOKEN_COOKIE_NAME
from app.core.config import get_settings


def _unique_credentials(tag: str) -> tuple[str, str]:
    """Generate unique email and username to avoid collisions with local dev data"""
    suffix = uuid4().hex[:8]
    return f"{tag}.{suffix}@cineverse.app", f"{tag}_{suffix}"


async def test_register_and_get_me_flow(integration_client: AsyncClient) -> None:
    """Verify user registration persists to PostgreSQL, sets refresh cookie, and unlocks /me"""
    prefix = get_settings().api_v1_prefix
    email, username = _unique_credentials("nolan")

    register_resp = await integration_client.post(
        f"{prefix}/auth/register",
        json={
            "email": email.upper(),
            "username": username.upper(),
            "display_name": "  Christopher Nolan  ",
            "password": "Str0ngPassword!2026",
        },
    )

    assert register_resp.status_code == 201
    body = register_resp.json()
    assert body["user"]["email"] == email
    assert body["user"]["profile"]["username"] == username
    assert body["user"]["profile"]["display_name"] == "Christopher Nolan"
    assert body["user"]["profile"]["is_public"] is False
    assert "password_hash" not in body["user"]
    assert REFRESH_TOKEN_COOKIE_NAME in register_resp.cookies

    access_token = body["tokens"]["access_token"]
    me_resp = await integration_client.get(
        f"{prefix}/auth/me",
        headers={"Authorization": f"Bearer {access_token}"},
    )

    assert me_resp.status_code == 200
    assert me_resp.json()["id"] == body["user"]["id"]


async def test_register_rejects_duplicate_email_and_username(
    integration_client: AsyncClient,
) -> None:
    """Verify duplicate email or username returns unified 409 Conflict error"""
    prefix = get_settings().api_v1_prefix
    email, username = _unique_credentials("dup")
    other_email, other_username = _unique_credentials("other")

    base_user = {
        "email": email,
        "username": username,
        "password": "Str0ngPassword!2026",
    }

    first = await integration_client.post(f"{prefix}/auth/register", json=base_user)
    assert first.status_code == 201

    same_email = await integration_client.post(
        f"{prefix}/auth/register",
        json={**base_user, "username": other_username},
    )
    assert same_email.status_code == 409
    assert same_email.json()["error"]["code"] == "conflict"

    same_username = await integration_client.post(
        f"{prefix}/auth/register",
        json={**base_user, "email": other_email},
    )
    assert same_username.status_code == 409
    assert same_username.json()["error"]["code"] == "conflict"


async def test_login_success_and_invalid_credentials(
    integration_client: AsyncClient,
) -> None:
    """Verify login succeeds with valid credentials and returns identical 401 on failures"""
    prefix = get_settings().api_v1_prefix
    email, username = _unique_credentials("login")
    unknown_email_addr, _ = _unique_credentials("nobody")

    await integration_client.post(
        f"{prefix}/auth/register",
        json={
            "email": email,
            "username": username,
            "password": "Str0ngPassword!2026",
        },
    )

    ok_resp = await integration_client.post(
        f"{prefix}/auth/login",
        json={"email": email.upper(), "password": "Str0ngPassword!2026"},
    )
    assert ok_resp.status_code == 200
    assert ok_resp.json()["tokens"]["access_token"]

    wrong_pw = await integration_client.post(
        f"{prefix}/auth/login",
        json={"email": email, "password": "WrongPassword!"},
    )
    unknown_email = await integration_client.post(
        f"{prefix}/auth/login",
        json={"email": unknown_email_addr, "password": "WrongPassword!"},
    )

    assert wrong_pw.status_code == 401
    assert unknown_email.status_code == 401
    assert wrong_pw.json()["error"]["message"] == unknown_email.json()["error"]["message"]


async def test_refresh_token_rotation_revokes_old_token(
    integration_client: AsyncClient,
) -> None:
    """Verify /refresh rotates the token and invalidates the previous refresh JWT in Redis"""
    prefix = get_settings().api_v1_prefix
    email, username = _unique_credentials("rotate")

    reg = await integration_client.post(
        f"{prefix}/auth/register",
        json={
            "email": email,
            "username": username,
            "password": "Str0ngPassword!2026",
        },
    )
    old_refresh_cookie = reg.cookies[REFRESH_TOKEN_COOKIE_NAME]

    refreshed = await integration_client.post(f"{prefix}/auth/refresh")
    assert refreshed.status_code == 200
    new_refresh_cookie = refreshed.cookies[REFRESH_TOKEN_COOKIE_NAME]
    assert new_refresh_cookie != old_refresh_cookie

    integration_client.cookies.clear()
    integration_client.cookies.set(REFRESH_TOKEN_COOKIE_NAME, old_refresh_cookie)
    replay_resp = await integration_client.post(f"{prefix}/auth/refresh")
    assert replay_resp.status_code == 401
    assert replay_resp.json()["error"]["code"] == "unauthorized"


async def test_logout_revokes_refresh_token(integration_client: AsyncClient) -> None:
    """Verify /logout returns 204 and prevents subsequent /refresh calls with the same token"""
    prefix = get_settings().api_v1_prefix
    email, username = _unique_credentials("logout")

    reg = await integration_client.post(
        f"{prefix}/auth/register",
        json={
            "email": email,
            "username": username,
            "password": "Str0ngPassword!2026",
        },
    )
    refresh_cookie = reg.cookies[REFRESH_TOKEN_COOKIE_NAME]

    logout_resp = await integration_client.post(f"{prefix}/auth/logout")
    assert logout_resp.status_code == 204

    integration_client.cookies.clear()
    integration_client.cookies.set(REFRESH_TOKEN_COOKIE_NAME, refresh_cookie)
    refresh_after_logout = await integration_client.post(f"{prefix}/auth/refresh")
    assert refresh_after_logout.status_code == 401


async def test_me_requires_bearer_token(integration_client: AsyncClient) -> None:
    """Verify /me returns unified 401 JSON when Authorization header is omitted"""
    prefix = get_settings().api_v1_prefix

    resp = await integration_client.get(f"{prefix}/auth/me")

    assert resp.status_code == 401
    assert resp.json()["error"]["code"] == "unauthorized"
