from datetime import date
from decimal import Decimal

from pydantic import BaseModel, Field, field_validator


class TMDBGenreDTO(BaseModel):
    """Genre item returned by TMDB /genre/movie/list or movie details"""

    id: int
    name: str


class TMDBGenreListResponse(BaseModel):
    """Response envelope for GET /genre/movie/list"""

    genres: list[TMDBGenreDTO]


class TMDBMovieSummaryDTO(BaseModel):
    """Compact movie representation returned in search, trending, and popular lists"""

    id: int
    title: str
    overview: str | None = None
    release_date: date | None = None
    poster_path: str | None = None
    backdrop_path: str | None = None
    original_language: str | None = None
    vote_average: Decimal | None = None
    popularity: Decimal | None = None
    genre_ids: list[int] = Field(default_factory=list)

    @field_validator("release_date", mode="before")
    @classmethod
    def parse_empty_release_date(cls, value: object) -> object:
        """Convert TMDB empty string release_date into None before date parsing"""
        if value == "":
            return None
        return value


class TMDBPaginatedMoviesResponse(BaseModel):
    """Standard TMDB v3 paginated list envelope (20 items per page)"""

    page: int
    results: list[TMDBMovieSummaryDTO]
    total_pages: int
    total_results: int


class TMDBMovieDetailsDTO(BaseModel):
    """Full movie details returned by GET /movie/{movie_id}"""

    id: int
    title: str
    overview: str | None = None
    release_date: date | None = None
    runtime: int | None = None
    poster_path: str | None = None
    backdrop_path: str | None = None
    original_language: str | None = None
    vote_average: Decimal | None = None
    popularity: Decimal | None = None
    genres: list[TMDBGenreDTO] = Field(default_factory=list)

    @field_validator("release_date", mode="before")
    @classmethod
    def parse_empty_release_date(cls, value: object) -> object:
        """Convert TMDB empty string release_date into None before date parsing"""
        if value == "":
            return None
        return value
