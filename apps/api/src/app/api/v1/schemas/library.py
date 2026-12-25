from datetime import date, datetime
from decimal import Decimal
from uuid import UUID

from pydantic import BaseModel, Field, field_validator, model_validator

from app.api.v1.schemas.movies import BACKDROP_SIZE, POSTER_SIZE, TMDB_IMAGE_BASE_URL
from app.infrastructure.models.library import MediaStatus, UserMovieEntry
from app.infrastructure.models.movie import Genre, Movie


def _resolve_image_url(path: str | None, size: str) -> str | None:
    """Convert a relative TMDB path stored in PostgreSQL into a full CDN URL"""
    if not path:
        return None
    return f"{TMDB_IMAGE_BASE_URL}/{size}{path}"


class AddLibraryEntryRequest(BaseModel):
    """Input payload for adding a movie to a user's library"""

    tmdb_id: int = Field(..., ge=1, examples=[157336], description="External TMDB movie ID")
    status: MediaStatus = Field(
        default=MediaStatus.WATCHLIST,
        description="Initial watch status ('watchlist' or 'watched')",
    )
    is_favorite: bool = Field(default=False, description="Mark movie as a personal favorite")
    personal_rating: int | None = Field(
        default=None,
        ge=1,
        le=10,
        examples=[9],
        description="Personal score from 1 to 10 (allowed only when status='watched')",
    )
    watched_at: datetime | None = Field(
        default=None, description="Optional UTC timestamp when the movie was watched"
    )
    note: str | None = Field(
        default=None,
        max_length=2000,
        examples=["Incredible score by Hans Zimmer!"],
        description="Optional personal note or review",
    )

    @field_validator("note")
    @classmethod
    def normalize_note(cls, value: str | None) -> str | None:
        """Trim surrounding whitespace and convert blank-only notes to None"""
        if value is None:
            return None
        return value.strip() or None


class UpdateLibraryEntryRequest(BaseModel):
    """Input payload for partially updating a personal library entry"""

    status: MediaStatus | None = Field(
        default=None,
        description="New watch status ('watchlist' or 'watched')",
    )
    is_favorite: bool | None = Field(
        default=None,
        description="Mark movie as a personal favorite",
    )
    personal_rating: int | None = Field(
        default=None,
        ge=1,
        le=10,
        description="Personal score (1-10), or explicit null to clear the rating",
    )
    watched_at: datetime | None = Field(
        default=None, description="Optional UTC timestamp when the movie was watched"
    )
    note: str | None = Field(
        default=None,
        max_length=2000,
        description="Optional personal note or review",
    )

    @field_validator("note")
    @classmethod
    def normalize_note(cls, value: str | None) -> str | None:
        """Trim surrounding whitespace and convert blank-only notes to None"""
        if value is None:
            return None
        return value.strip() or None

    @model_validator(mode="after")
    def validate_patch_semantics(self) -> UpdateLibraryEntryRequest:
        """Reject empty PATCH bodies and explicit null values on non-nullable columns"""
        if not self.model_fields_set:
            raise ValueError("At least one field must be provided for update")
        if "status" in self.model_fields_set and self.status is None:
            raise ValueError("status cannot be null")
        if "is_favorite" in self.model_fields_set and self.is_favorite is None:
            raise ValueError("is_favorite cannot be null")
        return self


class LibraryGenreResponse(BaseModel):
    """Persisted genre summary embedded in a library movie"""

    tmdb_id: int
    slug: str
    name: str

    @classmethod
    def from_orm_model(cls, genre: Genre) -> LibraryGenreResponse:
        """Build response DTO from a SQLAlchemy Genre ORM instance"""
        return cls(tmdb_id=genre.external_id, slug=genre.slug, name=genre.name)


class LibraryMovieResponse(BaseModel):
    """Persisted movie metadata embedded inside a user library entry"""

    id: UUID = Field(description="Internal Cineverse UUIDv7 movie identifier")
    tmdb_id: int = Field(description="External TMDB movie identifier")
    title: str
    overview: str | None = None
    release_date: date | None = None
    runtime: int | None = Field(default=None, description="Movie duration in minutes")
    poster_url: str | None = Field(default=None, description="Full CDN URL for movie poster")
    backdrop_url: str | None = Field(default=None, description="Full CDN URL for backdrop image")
    original_language: str | None = Field(default=None, description="ISO 639-1 language code")
    tmdb_vote_average: Decimal | None = Field(default=None, description="Average TMDB user rating")
    genres: list[LibraryGenreResponse] = Field(default_factory=list)

    @classmethod
    def from_orm_model(cls, movie: Movie) -> LibraryMovieResponse:
        """Build response DTO from a SQLAlchemy Movie ORM instance"""
        return cls(
            id=movie.id,
            tmdb_id=movie.external_id,
            title=movie.title,
            overview=movie.overview,
            release_date=movie.release_date,
            runtime=movie.runtime,
            poster_url=_resolve_image_url(movie.poster_path, POSTER_SIZE),
            backdrop_url=_resolve_image_url(movie.backdrop_path, BACKDROP_SIZE),
            original_language=movie.original_language,
            tmdb_vote_average=movie.tmdb_vote_average,
            genres=[LibraryGenreResponse.from_orm_model(genre) for genre in movie.genres],
        )


class LibraryEntryResponse(BaseModel):
    """Full representation of a user's personal movie library entry"""

    id: UUID
    status: MediaStatus
    is_favorite: bool
    personal_rating: int | None = None
    watched_at: datetime | None = None
    note: str | None = None
    created_at: datetime
    updated_at: datetime
    movie: LibraryMovieResponse

    @classmethod
    def from_orm_model(cls, entry: UserMovieEntry) -> LibraryEntryResponse:
        """Build response DTO from a SQLAlchemy UserMovieEntry ORM instance"""
        return cls(
            id=entry.id,
            status=MediaStatus(entry.status),
            is_favorite=entry.is_favorite,
            personal_rating=entry.personal_rating,
            watched_at=entry.watched_at,
            note=entry.note,
            created_at=entry.created_at,
            updated_at=entry.updated_at,
            movie=LibraryMovieResponse.from_orm_model(entry.movie),
        )


class PaginatedLibraryResponse(BaseModel):
    """Paginated envelope for GET /api/v1/library"""

    page: int
    page_size: int
    total: int
    total_pages: int
    items: list[LibraryEntryResponse]

    @classmethod
    def build(
        cls,
        *,
        items: list[UserMovieEntry],
        total: int,
        page: int,
        page_size: int,
    ) -> PaginatedLibraryResponse:
        """Assemble pagination metadata"""
        total_pages = (total + page_size - 1) // page_size if total > 0 else 0
        return cls(
            page=page,
            page_size=page_size,
            total=total,
            total_pages=total_pages,
            items=[LibraryEntryResponse.from_orm_model(item) for item in items],
        )
