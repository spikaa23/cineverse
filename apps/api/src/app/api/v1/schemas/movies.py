from datetime import date
from decimal import Decimal

from pydantic import BaseModel, Field

from app.infrastructure.tmdb.schemas import (
    TMDBGenreDTO,
    TMDBMovieDetailsDTO,
    TMDBMovieSummaryDTO,
    TMDBPaginatedMoviesResponse,
)

TMDB_IMAGE_BASE_URL = "https://image.tmdb.org/t/p"
POSTER_SIZE = "w500"
BACKDROP_SIZE = "w1280"


def build_tmdb_image_url(path: str | None, size: str) -> str | None:
    """Resolve a relative TMDB image path into a full CDN URL"""
    if not path:
        return None
    return f"{TMDB_IMAGE_BASE_URL}/{size}{path}"


class GenreResponse(BaseModel):
    """Movie genre representation exposed by Cineverse API"""

    tmdb_id: int = Field(description="Exxternal TMDB genre identifier")
    name: str = Field(description="Localized genre name")

    @classmethod
    def from_tmdb(cls, dto: TMDBGenreDTO) -> GenreResponse:
        """Translate a raw TMDBGenreDTO into the public API contract"""
        return cls(tmdb_id=dto.id, name=dto.name)


class MovieSummaryResponse(BaseModel):
    """Compact movie card used in search, popular, and trending feeds"""

    tmdb_id: int = Field(description="External TMDB movie identifier")
    title: str
    overview: str | None = None
    release_date: date | None = None
    poster_url: str | None = Field(default=None, description="Full CDN URL for movie poster")
    backdrop_url: str | None = Field(default=None, description="Full CDN URL for backdrop image")
    original_language: str | None = Field(default=None, description="ISO 639-1 language code")
    vote_average: Decimal | None = Field(default=None, description="Average TMDB user rating")
    popularity: Decimal | None = Field(default=None, description="TMDB popularity score")
    genre_ids: list[int] = Field(default_factory=list)

    @classmethod
    def from_tmdb(cls, dto: TMDBMovieSummaryDTO) -> MovieSummaryResponse:
        """Translate a raw TMDBMovieSummaryDTO into the public API contract"""
        return cls(
            tmdb_id=dto.id,
            title=dto.title,
            overview=dto.overview,
            release_date=dto.release_date,
            poster_url=build_tmdb_image_url(dto.poster_path, POSTER_SIZE),
            backdrop_url=build_tmdb_image_url(dto.backdrop_path, BACKDROP_SIZE),
            original_language=dto.original_language,
            vote_average=dto.vote_average,
            popularity=dto.popularity,
            genre_ids=dto.genre_ids,
        )


class PaginatedMoviesResponse(BaseModel):
    """Paginated list of movie summaries"""

    page: int
    total_pages: int
    total_results: int
    results: list[MovieSummaryResponse]

    @classmethod
    def from_tmdb(cls, dto: TMDBPaginatedMoviesResponse) -> PaginatedMoviesResponse:
        """Translate a raw TMDBPaginatedMoviesResponse into the public API contract"""
        return cls(
            page=dto.page,
            total_pages=dto.total_pages,
            total_results=dto.total_results,
            results=[MovieSummaryResponse.from_tmdb(movie) for movie in dto.results],
        )


class MovieDetailsResponse(BaseModel):
    """Full movie details card"""

    tmdb_id: int = Field(description="External TMDB movie identifier")
    title: str
    overview: str | None = None
    release_date: date | None = None
    runtime: int | None = Field(default=None, description="Movie duration in minutes")
    poster_url: str | None = Field(default=None, description="Full CDN URL for movie poster")
    backdrop_url: str | None = Field(default=None, description="Full CDN URL for backdrop image")
    original_language: str | None = Field(default=None, description="ISO 639-1 language code")
    vote_average: Decimal | None = Field(default=None, description="Average TMDB user rating")
    popularity: Decimal | None = Field(default=None, description="TMDB popularity score")
    genres: list[GenreResponse] = Field(default_factory=list)

    @classmethod
    def from_tmdb(cls, dto: TMDBMovieDetailsDTO) -> MovieDetailsResponse:
        """Translate a raw TMDBMovieDetailsDTO into the public API contract"""
        return cls(
            tmdb_id=dto.id,
            title=dto.title,
            overview=dto.overview,
            release_date=dto.release_date,
            runtime=dto.runtime,
            poster_url=build_tmdb_image_url(dto.poster_path, POSTER_SIZE),
            backdrop_url=build_tmdb_image_url(dto.backdrop_path, BACKDROP_SIZE),
            original_language=dto.original_language,
            vote_average=dto.vote_average,
            popularity=dto.popularity,
            genres=[GenreResponse.from_tmdb(genre) for genre in dto.genres],
        )
