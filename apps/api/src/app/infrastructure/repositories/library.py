from dataclasses import dataclass
from datetime import datetime
from enum import StrEnum
from typing import Any, Final
from uuid import UUID

from sqlalchemy import ColumnElement, UnaryExpression, delete, func, select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import InstrumentedAttribute, joinedload

from app.infrastructure.models.library import MediaStatus, UserMovieEntry
from app.infrastructure.models.movie import Movie


class LibrarySortBy(StrEnum):
    """Whitelisted columns allowed for sorting user library queries"""

    UPDATED_AT = "updated_at"
    CREATED_AT = "created_at"
    PERSONAL_RATING = "personal_rating"
    WATCHED_AT = "watched_at"


class SortOrder(StrEnum):
    """Sorting direction for paginated queries"""

    ASC = "asc"
    DESC = "desc"


@dataclass(frozen=True, slots=True)
class LibraryPage:
    """Internal DTO carrying a paginated slice of library entries and total count"""

    items: list[UserMovieEntry]
    total: int


class LibraryRepository:
    """Data-access repository for UserMovieEntry with BOLA-safe user scoping"""

    _SORT_COLUMNS: Final[frozendict[LibrarySortBy, InstrumentedAttribute[Any]]] = frozendict(
        {  # pyright: ignore[reportCallIssue]
            LibrarySortBy.UPDATED_AT: UserMovieEntry.updated_at,
            LibrarySortBy.CREATED_AT: UserMovieEntry.created_at,
            LibrarySortBy.PERSONAL_RATING: UserMovieEntry.personal_rating,
            LibrarySortBy.WATCHED_AT: UserMovieEntry.watched_at,
        }
    )

    def __init__(self, session: AsyncSession) -> None:
        self._session = session

    async def get_by_id_for_user(
        self,
        *,
        entry_id: UUID,
        user_id: UUID,
    ) -> UserMovieEntry | None:
        """Fetch a single library entry owned by user_id with movie and genres eagerly loaded"""
        stmt = (
            select(UserMovieEntry)
            .options(joinedload(UserMovieEntry.movie).selectinload(Movie.genres))
            .where(UserMovieEntry.id == entry_id, UserMovieEntry.user_id == user_id)
        )
        result = await self._session.execute(stmt)
        return result.scalar_one_or_none()

    async def get_by_user_and_movie(
        self, *, user_id: UUID, movie_id: UUID
    ) -> UserMovieEntry | None:
        """Fetch a single library entry owned by user_id for a specific movie"""
        stmt = (
            select(UserMovieEntry)
            .options(joinedload(UserMovieEntry.movie).selectinload(Movie.genres))
            .where(UserMovieEntry.user_id == user_id, UserMovieEntry.movie_id == movie_id)
        )
        result = await self._session.execute(stmt)
        return result.scalar_one_or_none()

    async def list_for_user(
        self,
        *,
        user_id: UUID,
        status: MediaStatus | None = None,
        is_favorite: bool | None = None,
        sort_by: LibrarySortBy = LibrarySortBy.UPDATED_AT,
        sort_order: SortOrder = SortOrder.DESC,
        page: int = 1,
        page_size: int = 20,
    ) -> LibraryPage:
        """Return a filtered, deterministically sorted page of entries owned by user_id"""
        filters: list[ColumnElement[bool]] = [UserMovieEntry.user_id == user_id]
        if status is not None:
            filters.append(UserMovieEntry.status == status.value)
        if is_favorite is not None:
            filters.append(UserMovieEntry.is_favorite == is_favorite)

        count_stmt = select(func.count()).select_from(UserMovieEntry).where(*filters)
        total: int = (await self._session.execute(count_stmt)).scalar_one()

        if total == 0:
            return LibraryPage(items=[], total=0)

        order_by_clauses = self._build_order_by(sort_by=sort_by, sort_order=sort_order)
        offset = (page - 1) * page_size

        stmt = (
            select(UserMovieEntry)
            .options(joinedload(UserMovieEntry.movie).selectinload(Movie.genres))
            .where(*filters)
            .order_by(*order_by_clauses)
            .limit(page_size)
            .offset(offset)
        )
        result = await self._session.execute(stmt)
        items = list(result.scalars().all())
        return LibraryPage(items=items, total=total)

    async def create(
        self,
        *,
        user_id: UUID,
        movie_id: UUID,
        status: MediaStatus,
        is_favorite: bool,
        personal_rating: int | None,
        watched_at: datetime | None,
        note: str | None,
    ) -> UserMovieEntry:
        """Stage a new UserMovieEntry inside the current transaction"""
        entry = UserMovieEntry(
            user_id=user_id,
            movie_id=movie_id,
            status=status.value,
            is_favorite=is_favorite,
            personal_rating=personal_rating,
            watched_at=watched_at,
            note=note,
        )
        self._session.add(entry)
        await self._session.flush()
        return entry

    async def delete_for_user(self, *, entry_id: UUID, user_id: UUID) -> bool:
        """Delete a library entry owned by user_id; return True if deleted, False if not found"""
        stmt = (
            delete(UserMovieEntry)
            .where(UserMovieEntry.id == entry_id, UserMovieEntry.user_id == user_id)
            .returning(UserMovieEntry.id)
        )
        result = await self._session.execute(stmt)
        return result.scalar_one_or_none() is not None

    @classmethod
    def _build_order_by(
        cls,
        *,
        sort_by: LibrarySortBy,
        sort_order: SortOrder,
    ) -> tuple[UnaryExpression[Any], UnaryExpression[UUID]]:
        """Map whitelisted sort_by and sort_order to SQLAlchemy order_by clauses with nulls last"""
        target_col = cls._SORT_COLUMNS[sort_by]
        primary_order = (
            target_col.desc().nulls_last()
            if sort_order is SortOrder.DESC
            else target_col.asc().nulls_last()
        )

        tie_breaker = (
            UserMovieEntry.id.desc() if sort_order is SortOrder.DESC else UserMovieEntry.id.asc()
        )

        return primary_order, tie_breaker
