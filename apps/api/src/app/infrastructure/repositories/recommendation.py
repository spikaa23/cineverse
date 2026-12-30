from dataclasses import dataclass
from uuid import UUID

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.infrastructure.models.library import MediaStatus, UserMovieEntry
from app.infrastructure.models.movie import Genre, Movie, MovieGenre


@dataclass(frozen=True, slots=True)
class TasteSignalData:
    """Data class representing a user's taste signal for a movie"""

    tmdb_id: int
    status: MediaStatus
    is_favorite: bool
    personal_rating: int | None
    genre_ids: tuple[int, ...]


class RecommendationRepository:
    """Repository for fetching user taste signals from the database"""

    def __init__(self, session: AsyncSession) -> None:
        self._session = session

    async def get_user_taste_signals(self, *, user_id: UUID) -> list[TasteSignalData]:
        """Fetch all taste signals for a given user, including movie details and genres"""
        genre_ids_col = (
            func.array_agg(Genre.external_id)
            .filter(Genre.external_id.is_not(None))
            .label("genre_ids")
        )

        stmt = (
            select(
                Movie.external_id.label("tmdb_id"),
                UserMovieEntry.status.label("status"),
                UserMovieEntry.is_favorite.label("is_favorite"),
                UserMovieEntry.personal_rating.label("personal_rating"),
                genre_ids_col,
            )
            .select_from(UserMovieEntry)
            .join(Movie, Movie.id == UserMovieEntry.movie_id)
            .outerjoin(MovieGenre, MovieGenre.movie_id == Movie.id)
            .outerjoin(Genre, Genre.id == MovieGenre.genre_id)
            .where(UserMovieEntry.user_id == user_id)
            .group_by(
                UserMovieEntry.id,
                Movie.external_id,
                UserMovieEntry.status,
                UserMovieEntry.is_favorite,
                UserMovieEntry.personal_rating,
            )
        )

        rows = (await self._session.execute(stmt)).all()
        signals: list[TasteSignalData] = []

        for row in rows:
            raw_genres: list[int] | None = row.genre_ids
            genre_ids = tuple(int(genre_id) for genre_id in raw_genres) if raw_genres else ()
            signals.append(
                TasteSignalData(
                    tmdb_id=int(row.tmdb_id),
                    status=MediaStatus(row.status),
                    is_favorite=bool(row.is_favorite),
                    personal_rating=(
                        int(row.personal_rating) if row.personal_rating is not None else None
                    ),
                    genre_ids=genre_ids,
                )
            )

        return signals
