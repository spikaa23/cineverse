from typing import Annotated

from fastapi import APIRouter, Cookie, Depends, Response, status

from app.api.dependencies import AuthServiceDep, CurrentUserDep, SettingsDep, rate_limit
from app.api.v1.schemas.auth import (
    AuthResponse,
    LoginRequest,
    RegisterRequest,
    TokenResponse,
    UserResponse,
)
from app.core.config import Settings
from app.core.exceptions import UnauthorizedError

router = APIRouter(prefix="/auth", tags=["auth"])

REFRESH_TOKEN_COOKIE_NAME = "cineverse_refresh_token"


def _set_refresh_cookie(response: Response, refresh_token: str, settings: Settings) -> None:
    """Attach the refresh JWT as an HttpOnly cookie to the response"""
    response.set_cookie(
        key=REFRESH_TOKEN_COOKIE_NAME,
        value=refresh_token,
        max_age=settings.refresh_token_expire_days * 24 * 60 * 60,
        httponly=True,
        secure=settings.environment == "production",
        samesite="lax",
        path=f"{settings.api_v1_prefix}/auth",
    )


def _clear_refresh_cookie(response: Response, settings: Settings) -> None:
    """Expire the refresh cookie using identical attributes so browsers drop it"""
    response.delete_cookie(
        key=REFRESH_TOKEN_COOKIE_NAME,
        httponly=True,
        secure=settings.environment == "production",
        samesite="lax",
        path=f"{settings.api_v1_prefix}/auth",
    )


@router.post(
    "/register",
    response_model=AuthResponse,
    status_code=status.HTTP_201_CREATED,
    dependencies=[Depends(rate_limit(scope="auth:register", limit=5, window_seconds=60))],
)
async def register(
    payload: RegisterRequest,
    response: Response,
    auth_service: AuthServiceDep,
    settings: SettingsDep,
) -> AuthResponse:
    """Register a new user account and issue initial access/refresh tokens"""
    result = await auth_service.register(
        email=str(payload.email),
        password=payload.password,
        username=payload.username,
        display_name=payload.display_name,
    )
    _set_refresh_cookie(response, result.tokens.refresh_token, settings)
    return AuthResponse(
        user=UserResponse.model_validate(result.user),
        tokens=TokenResponse(
            access_token=result.tokens.access_token,
            expires_in=result.tokens.access_expires_in,
        ),
    )


@router.post(
    "/login",
    response_model=AuthResponse,
    dependencies=[Depends(rate_limit(scope="auth:login", limit=5, window_seconds=60))],
)
async def login(
    payload: LoginRequest,
    response: Response,
    auth_service: AuthServiceDep,
    settings: SettingsDep,
) -> AuthResponse:
    """Authenticate an existing user by email and password and issue new access/refresh tokens"""
    result = await auth_service.login(
        email=str(payload.email),
        password=payload.password,
    )
    _set_refresh_cookie(response, result.tokens.refresh_token, settings)
    return AuthResponse(
        user=UserResponse.model_validate(result.user),
        tokens=TokenResponse(
            access_token=result.tokens.access_token,
            expires_in=result.tokens.access_expires_in,
        ),
    )


@router.post(
    "/refresh",
    response_model=TokenResponse,
    dependencies=[Depends(rate_limit(scope="auth:refresh", limit=10, window_seconds=60))],
)
async def refresh(
    response: Response,
    auth_service: AuthServiceDep,
    settings: SettingsDep,
    refresh_token: Annotated[str | None, Cookie(alias=REFRESH_TOKEN_COOKIE_NAME)] = None,
) -> TokenResponse:
    """Rotate the HttpOnly refresh token and return a new access token"""
    if not refresh_token:
        raise UnauthorizedError("Refresh token cookie is missing")

    tokens = await auth_service.refresh(refresh_token=refresh_token)
    _set_refresh_cookie(response, tokens.refresh_token, settings)
    return TokenResponse(
        access_token=tokens.access_token,
        expires_in=tokens.access_expires_in,
    )


@router.post("/logout", status_code=status.HTTP_204_NO_CONTENT)
async def logout(
    response: Response,
    auth_service: AuthServiceDep,
    settings: SettingsDep,
    refresh_token: Annotated[str | None, Cookie(alias=REFRESH_TOKEN_COOKIE_NAME)] = None,
) -> None:
    """Revoke the refresh token and clear the HttpOnly cookie"""
    if refresh_token:
        await auth_service.logout(refresh_token=refresh_token)
    _clear_refresh_cookie(response, settings)


@router.get("/me", response_model=UserResponse)
async def get_me(current_user: CurrentUserDep) -> UserResponse:
    """Return the authenticated user's account and profile details"""
    return UserResponse.model_validate(current_user)
