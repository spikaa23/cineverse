from typing import Annotated, Literal

from fastapi import APIRouter, Depends, Path, Query

from app.api.dependencies import CatalogServiceDep, rate_limit
from app.api.v1.schemas.movies import (
    GenreResponse,
    MovieDetailsResponse,
    PaginatedMoviesResponse,
)

router = APIRouter(prefix="/movies", tags=["movies"])

LanguageQuery = Annotated[
    str,
    Query(
        pattern=r"^[a-z]{2}-[A-Z]{2}$",
        description="BCP-47 locale tag supported by TMDB (e.g. en-US)",
    ),
]
PageQuery = Annotated[
    int,
    Query(ge=1, le=500, description="Result page number (TMDB allows 1..500)"),
]


@router.get(
    "/search",
    response_model=PaginatedMoviesResponse,
    dependencies=[Depends(rate_limit(scope="catalog:search", limit=30, window_seconds=60))],
)
async def search_movies(
    catalog_service: CatalogServiceDep,
    query: Annotated[str, Query(min_length=1, max_length=200, description="Search query string")],
    page: PageQuery = 1,
    language: LanguageQuery = "en-US",
) -> PaginatedMoviesResponse:
    """Search movies by title via Redis Cache-Aside backed by TMDB"""
    raw = await catalog_service.search_movies(query=query, page=page, language=language)
    return PaginatedMoviesResponse.from_tmdb(raw)


@router.get("/popular", response_model=PaginatedMoviesResponse)
async def get_popular_movies(
    catalog_service: CatalogServiceDep,
    page: PageQuery = 1,
    language: LanguageQuery = "en-US",
) -> PaginatedMoviesResponse:
    """Get popular movies via Redis Cache-Aside backed by TMDB"""
    raw = await catalog_service.get_popular_movies(page=page, language=language)
    return PaginatedMoviesResponse.from_tmdb(raw)


@router.get("/trending", response_model=PaginatedMoviesResponse)
async def get_trending_movies(
    catalog_service: CatalogServiceDep,
    time_window: Annotated[
        Literal["day", "week"],
        Query(description="Trending aggregation window"),
    ] = "week",
    page: PageQuery = 1,
    language: LanguageQuery = "en-US",
) -> PaginatedMoviesResponse:
    """Get trending movies for day/week via Redis Cache-Aside backed by TMDB"""
    raw = await catalog_service.get_trending_movies(
        time_window=time_window, page=page, language=language
    )
    return PaginatedMoviesResponse.from_tmdb(raw)


@router.get("/genres", response_model=list[GenreResponse])
async def get_movie_genres(
    catalog_service: CatalogServiceDep,
    language: LanguageQuery = "en-US",
) -> list[GenreResponse]:
    """Return official movie genres dictionary (synced into PostgreSQL on cache miss)"""
    raw_genres = await catalog_service.get_genres(language=language)
    return [GenreResponse.from_tmdb(genre) for genre in raw_genres]


@router.get("/{tmdb_id}", response_model=MovieDetailsResponse)
async def get_movie_details(
    catalog_service: CatalogServiceDep,
    tmdb_id: Annotated[int, Path(ge=1, description="TMDB movie identifier")],
    language: LanguageQuery = "en-US",
) -> MovieDetailsResponse:
    """Return full movie details and persist/update the movie record in PostgreSQL"""
    raw = await catalog_service.get_movie_details(tmdb_id=tmdb_id, language=language)
    return MovieDetailsResponse.from_tmdb(raw)
