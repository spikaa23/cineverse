from dataclasses import dataclass
from decimal import Decimal
from uuid import UUID

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.infrastructure.models.library import MediaStatus, UserMovieEntry
from app.infrastructure.models.movie import Genre, Movie, MovieGenre


@dataclass(frozen=True, slots=True)
class OverviewStatsData:
    """Raw aggregated counters and totals for a user's movie library"""

    total_entries: int
    watched_count: int
    watchlist_count: int
    favorites_count: int
    rated_count: int
    average_rating: Decimal | None
    total_watch_time: int


@dataclass(frozen=True, slots=True)
class GenreStatsData:
    """Aggregated watch count and average rating for a single genre"""

    tmdb_id: int
    slug: str
    name: str
    movies_count: int
    average_rating: Decimal | None


class StatsRepository:
    """Read-only analytical repository executing single-pass aggregations"""

    def __init__(self, session: AsyncSession) -> None:
        self._session = session

    async def get_overview(self, *, user_id: UUID) -> OverviewStatsData:
        """Compute library counters, average rating, and total watch time in one scan"""
        watched_cond = UserMovieEntry.status == MediaStatus.WATCHED.value
        watchlist_cond = UserMovieEntry.status == MediaStatus.WATCHLIST.value

        stmt = (
            select(
                func.count().label("total_entries"),
                func.count().filter(watched_cond).label("watched_count"),
                func.count().filter(watchlist_cond).label("watchlist_count"),
                func.count().filter(UserMovieEntry.is_favorite.is_(True)).label("favorites_count"),
                func.count(UserMovieEntry.personal_rating).label("rated_count"),
                func.round(func.avg(UserMovieEntry.personal_rating), 2).label("average_rating"),
                func.coalesce(
                    func.sum(Movie.runtime).filter(watched_cond),
                    0,
                ).label("total_watch_time"),
            )
            .select_from(UserMovieEntry)
            .join(Movie, Movie.id == UserMovieEntry.movie_id)
            .where(UserMovieEntry.user_id == user_id)
        )

        row = (await self._session.execute(stmt)).one()
        return OverviewStatsData(
            total_entries=int(row.total_entries),
            watched_count=int(row.watched_count),
            watchlist_count=int(row.watchlist_count),
            favorites_count=int(row.favorites_count),
            rated_count=int(row.rated_count),
            average_rating=Decimal(str(row.average_rating))
            if row.average_rating is not None
            else None,
            total_watch_time=int(row.total_watch_time),
        )

    async def get_top_genres(self, *, user_id: UUID, limit: int = 5) -> list[GenreStatsData]:
        """Return top watched genres ranked by movie count and average personal rating"""
        movies_count_col = func.count(UserMovieEntry.id).label("movies_count")
        avg_rating_col = func.round(func.avg(UserMovieEntry.personal_rating), 2).label(
            "average_rating"
        )

        stmt = (
            select(
                Genre.external_id.label("tmdb_id"),
                Genre.slug.label("slug"),
                Genre.name.label("name"),
                movies_count_col,
                avg_rating_col,
            )
            .select_from(UserMovieEntry)
            .join(MovieGenre, MovieGenre.movie_id == UserMovieEntry.movie_id)
            .join(Genre, Genre.id == MovieGenre.genre_id)
            .where(
                UserMovieEntry.user_id == user_id,
                UserMovieEntry.status == MediaStatus.WATCHED.value,
            )
            .group_by(Genre.id, Genre.external_id, Genre.slug, Genre.name)
            .order_by(
                movies_count_col.desc(),
                avg_rating_col.desc().nulls_last(),
                Genre.name.asc(),
            )
            .limit(limit)
        )

        rows = (await self._session.execute(stmt)).all()
        return [
            GenreStatsData(
                tmdb_id=int(row.tmdb_id),
                slug=str(row.slug),
                name=str(row.name),
                movies_count=int(row.movies_count),
                average_rating=Decimal(str(row.average_rating))
                if row.average_rating is not None
                else None,
            )
            for row in rows
        ]

    async def get_rating_counts(self, *, user_id: UUID) -> dict[int, int]:
        """Return mapping {personal_rating: count} for all rated entries of a user"""
        stmt = (
            select(
                UserMovieEntry.personal_rating.label("rating"),
                func.count().label("movies_count"),
            )
            .where(
                UserMovieEntry.user_id == user_id,
                UserMovieEntry.personal_rating.is_not(None),
            )
            .group_by(UserMovieEntry.personal_rating)
            .order_by(UserMovieEntry.personal_rating.asc())
        )

        rows = (await self._session.execute(stmt)).all()
        return {int(row.rating): int(row.movies_count) for row in rows}
