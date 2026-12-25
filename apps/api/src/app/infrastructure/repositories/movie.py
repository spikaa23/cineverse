import re
from uuid import UUID

from sqlalchemy import delete, func, select
from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import selectinload

from app.infrastructure.models.movie import Genre, Movie, MovieGenre
from app.infrastructure.tmdb.schemas import TMDBGenreDTO, TMDBMovieDetailsDTO

_SLUG_NON_ALNUM_RE = re.compile(r"[^a-z0-9]+")


def _slugify(name: str) -> str:
    """Convert a genre name into a URL-safe slug"""
    return _SLUG_NON_ALNUM_RE.sub("-", name.strip().lower()).strip("-")


class MovieRepository:
    """Data-access repository for Movie and Genre entities"""

    def __init__(self, session: AsyncSession) -> None:
        self._session = session

    async def get_by_id(self, movie_id: UUID) -> Movie | None:
        """Fetch a persisted movie with its genres by internal UUID"""
        stmt = select(Movie).options(selectinload(Movie.genres)).where(Movie.id == movie_id)
        result = await self._session.execute(stmt)
        return result.scalar_one_or_none()

    async def get_by_tmdb_id(self, tmdb_id: int) -> Movie | None:
        """Fetch a persisted movie with its genres by TMDB external ID"""
        stmt = (
            select(Movie)
            .options(selectinload(Movie.genres))
            .where(Movie.provider_name == "tmdb", Movie.external_id == tmdb_id)
        )
        result = await self._session.execute(stmt)
        return result.scalar_one_or_none()

    async def list_genres(self) -> list[Genre]:
        """Fetch all persisted genres ordered alphabetically by name"""
        stmt = select(Genre).order_by(Genre.name.asc())
        result = await self._session.execute(stmt)
        return list(result.scalars().all())

    async def upsert_genres(self, genres: list[TMDBGenreDTO]) -> dict[int, int]:
        """Atomically insert or update genres and return tmdb_genre_id:internal_genre_id}"""
        if not genres:
            return {}

        rows = [
            {
                "external_id": genre.id,
                "name": genre.name,
                "slug": _slugify(genre.name),
            }
            for genre in genres
        ]

        insert_stmt = pg_insert(Genre).values(rows)
        stmt = insert_stmt.on_conflict_do_update(
            index_elements=[Genre.external_id],
            set_={
                "name": insert_stmt.excluded.name,
                "slug": insert_stmt.excluded.slug,
            },
        ).returning(Genre.external_id, Genre.id)

        result = await self._session.execute(stmt)
        return {int(ext_id): int(internal_id) for ext_id, internal_id in result.all()}

    async def upsert_movie_from_tmdb(self, dto: TMDBMovieDetailsDTO) -> Movie:
        """Atomically upsert a movie inside the current transaction"""
        genre_id_map = await self.upsert_genres(dto.genres)

        insert_stmt = pg_insert(Movie).values(
            provider_name="tmdb",
            external_id=dto.id,
            title=dto.title,
            overview=dto.overview,
            release_date=dto.release_date,
            runtime=dto.runtime,
            poster_path=dto.poster_path,
            backdrop_path=dto.backdrop_path,
            original_language=dto.original_language,
            tmdb_vote_average=dto.vote_average,
            tmdb_popularity=dto.popularity,
        )
        stmt = insert_stmt.on_conflict_do_update(
            index_elements=[Movie.provider_name, Movie.external_id],
            set_={
                "title": insert_stmt.excluded.title,
                "overview": insert_stmt.excluded.overview,
                "release_date": insert_stmt.excluded.release_date,
                "runtime": insert_stmt.excluded.runtime,
                "poster_path": insert_stmt.excluded.poster_path,
                "backdrop_path": insert_stmt.excluded.backdrop_path,
                "original_language": insert_stmt.excluded.original_language,
                "tmdb_vote_average": insert_stmt.excluded.tmdb_vote_average,
                "tmdb_popularity": insert_stmt.excluded.tmdb_popularity,
                "updated_at": func.now(),
            },
        ).returning(Movie.id)

        movie_id: UUID = (await self._session.execute(stmt)).scalar_one()

        internal_genre_ids = list(genre_id_map.values())
        if internal_genre_ids:
            await self._session.execute(
                delete(MovieGenre).where(
                    MovieGenre.movie_id == movie_id,
                    MovieGenre.genre_id.not_in(internal_genre_ids),
                )
            )
            link_rows = [
                {"movie_id": movie_id, "genre_id": genre_id} for genre_id in internal_genre_ids
            ]
            await self._session.execute(
                pg_insert(MovieGenre).values(link_rows).on_conflict_do_nothing()
            )
        else:
            await self._session.execute(delete(MovieGenre).where(MovieGenre.movie_id == movie_id))

        movie = await self.get_by_id(movie_id)
        if movie is None:
            raise RuntimeError(f"Upserted movie ({movie_id}) could not be reloaded")
        return movie
