from functools import lru_cache
from pathlib import Path
from typing import Literal

from pydantic import Field, SecretStr, computed_field
from pydantic_settings import BaseSettings, SettingsConfigDict

ROOT_DIR = Path(__file__).resolve().parents[5]
ROOT_ENV_FILE = ROOT_DIR / ".env"
LOGS_DIR = ROOT_DIR / "logs"


class Settings(BaseSettings):
    """Application configuration loaded from environment variables"""

    app_name: str = Field(default="Cineverse API", description="Application name")
    app_version: str = Field(default="1.0.0", description="Application version")
    environment: Literal["development", "staging", "production"] = Field(
        default="development", description="Deployment environment"
    )
    log_level: Literal["DEBUG", "INFO", "WARNING", "ERROR", "CRITICAL"] = Field(
        default="INFO", description="Logging level"
    )
    api_prefix: str = Field(default="/api/v1", description="API URL prefix for versioning")

    postgres_user: str = Field(..., description="PostgreSQL user name")
    postgres_password: SecretStr = Field(..., description="PostgreSQL user password")
    postgres_db: str = Field(..., description="PostgreSQL database name")
    postgres_host: str = Field(default="localhost", description="PostgreSQL host")
    postgres_port: int = Field(default=5435, ge=1024, le=65535, description="PostgreSQL port")

    redis_host: str = Field(default="localhost", description="Redis host")
    redis_port: int = Field(default=6378, ge=1024, le=65535, description="Redis port")
    redis_db: int = Field(default=0, ge=0, description="Redis database index")

    jwt_secret_key: SecretStr = Field(
        ..., min_length=32, description="Secret key used to sign JWT tokens"
    )
    jwt_algorithm: Literal["HS256", "HS384", "HS512"] = Field(
        default="HS256", description="JWT signing algorithm"
    )
    access_token_expire_minutes: int = Field(
        default=15, ge=1, le=1440, description="Access token TTL in minutes"
    )
    refresh_token_expire_days: int = Field(
        default=30, ge=1, le=365, description="Refresh token TTL in days"
    )

    cors_origins: list[str] = Field(
        default=["http://localhost:5173", "http://127.0.0.1:5173"],
        description="Allowed CORS origins for frontend clients",
    )

    tmdb_api_read_access_token: SecretStr = Field(
        ...,
        min_length=10,
        description="TMDB API Read Access Token (sent via Authorization: Bearer header)",
    )
    tmdb_base_url: str = Field(
        default="https://api.themoviedb.org/3", description="Base URL for TMDB API v3 REST API"
    )
    tmdb_timeout_seconds: float = Field(
        default=10.0,
        ge=1.0,
        le=60.0,
        description="Timeout for TMDB API HTTP requests in seconds",
    )

    model_config = SettingsConfigDict(
        env_file=str(ROOT_ENV_FILE),
        env_file_encoding="utf-8",
        extra="ignore",
        case_sensitive=False,
        frozen=True,
    )

    @computed_field
    @property
    def db_url(self) -> str:
        """Build async PostgreSQL connection DSN"""
        password = self.postgres_password.get_secret_value()
        return (
            f"postgresql+psycopg://{self.postgres_user}:{password}"
            f"@{self.postgres_host}:{self.postgres_port}/{self.postgres_db}"
        )

    @computed_field
    @property
    def redis_url(self) -> str:
        """Build Redis connection DSN"""
        return f"redis://{self.redis_host}:{self.redis_port}/{self.redis_db}"


@lru_cache(maxsize=1)
def get_settings() -> Settings:
    """Return cached singleton instance of application settings"""
    return Settings()  # pyright: ignore[reportCallIssue]
