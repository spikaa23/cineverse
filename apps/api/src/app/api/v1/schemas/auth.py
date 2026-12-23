from datetime import datetime
from uuid import UUID

from pydantic import BaseModel, ConfigDict, EmailStr, Field, field_validator


class RegisterRequest(BaseModel):
    """Input payload for a new user account registration"""

    email: EmailStr = Field(
        ...,
        max_length=255,
        examples=["nolan.fan@cineverse.app"],
        description="User email address",
    )
    username: str = Field(
        ...,
        min_length=3,
        max_length=32,
        pattern=r"^[a-zA-Z0-9_]+$",
        examples=["chris_n"],
        description="Unique public handle (letters, digits, underscores)",
    )
    display_name: str | None = Field(
        default=None,
        min_length=1,
        max_length=100,
        examples=["Christopher"],
        description="Human-readable display name (defaults to username)",
    )
    password: str = Field(
        ...,
        min_length=8,
        max_length=128,
        examples=["Str0ngP@ssw0rd!"],
        description="Plaintext password (8-128 characters)",
    )

    @field_validator("display_name")
    @classmethod
    def strip_display_name(cls, value: str | None) -> str | None:
        """Trim surrounding whitespace and reject blank-only display names"""
        if value is None:
            return None
        cleaned = value.strip()
        if not cleaned:
            raise ValueError("Display name cannot be empty or whitespace-only")
        return cleaned


class LoginRequest(BaseModel):
    """Input payload for email/password authentication"""

    email: EmailStr = Field(..., max_length=255, examples=["nolan.fan@cineverse.app"])
    password: str = Field(..., min_length=1, max_length=128)


class UserProfileResponse(BaseModel):
    """Public/private profile representation for a user account"""

    model_config = ConfigDict(from_attributes=True)

    username: str
    display_name: str
    is_public: bool


class UserResponse(BaseModel):
    """Safe user representation for API responses (excludes sensitive fields)"""

    model_config = ConfigDict(from_attributes=True)

    id: UUID
    email: EmailStr
    is_active: bool
    created_at: datetime
    profile: UserProfileResponse


class TokenResponse(BaseModel):
    """Access token payload returned in JSON body (refresh token is set in HttpOnly cookie)"""

    access_token: str
    token_type: str = Field(default="bearer")
    expires_in: int = Field(..., description="Access token lifetime in seconds")


class AuthResponse(BaseModel):
    """Combined response returned after successful registration or login"""

    user: UserResponse
    tokens: TokenResponse
