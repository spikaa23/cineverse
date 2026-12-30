from datetime import UTC, datetime
from uuid import UUID

from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.exceptions import BadRequestError, ConflictError, NotFoundError
from app.infrastructure.models.library import MediaStatus, UserMovieEntry
from app.infrastructure.repositories.library import (
    LibraryPage,
    LibraryRepository,
    LibrarySortBy,
    SortOrder,
)
from app.infrastructure.repositories.recommendation_cache import RecommendationCache
from app.infrastructure.repositories.stats_cache import StatsCache
from app.services.catalog import CatalogService

UNSET = sentinel("UNSET")


class LibraryService:
    """Business logic for managing a user's personal movie library"""

    def __init__(
        self,
        *,
        session: AsyncSession,
        library_repo: LibraryRepository,
        catalog_service: CatalogService,
        stats_cache: StatsCache | None = None,
        recommendation_cache: RecommendationCache | None = None,
    ) -> None:
        self._session = session
        self._library_repo = library_repo
        self._catalog_service = catalog_service
        self._stats_cache = stats_cache
        self._recommendation_cache = recommendation_cache

    async def add_entry(
        self,
        *,
        user_id: UUID,
        tmdb_id: int,
        status: MediaStatus = MediaStatus.WATCHLIST,
        is_favorite: bool = False,
        personal_rating: int | None = None,
        watched_at: datetime | None = None,
        note: str | None = None,
    ) -> UserMovieEntry:
        """Add a TMDB movie to the user's library, persisting the movie locally if needed"""
        self._validate_rating_invariant(status=status, personal_rating=personal_rating)

        resolved_watched_at = watched_at
        if status is MediaStatus.WATCHED and resolved_watched_at is None:
            resolved_watched_at = datetime.now(UTC)
        elif status is MediaStatus.WATCHLIST:
            resolved_watched_at = None

        movie = await self._catalog_service.ensure_movie_exists(tmdb_id)

        existing = await self._library_repo.get_by_user_and_movie(
            user_id=user_id,
            movie_id=movie.id,
        )
        if existing is not None:
            raise ConflictError("Movie is already in your library")

        try:
            entry = await self._library_repo.create(
                user_id=user_id,
                movie_id=movie.id,
                status=status,
                is_favorite=is_favorite,
                personal_rating=personal_rating,
                watched_at=resolved_watched_at,
                note=note,
            )
            await self._session.commit()
            await self._invalidate_user_caches(user_id)
        except IntegrityError as exc:
            await self._session.rollback()
            raise ConflictError("Movie is already in your library") from exc

        loaded = await self._library_repo.get_by_id_for_user(
            entry_id=entry.id,
            user_id=user_id,
        )
        if loaded is None:
            raise RuntimeError(f"Created library entry {entry.id} could not be reloaded")
        return loaded

    async def list_entries(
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
        """Return a filtered, sorted page of library entries belonging to user_id"""
        return await self._library_repo.list_for_user(
            user_id=user_id,
            status=status,
            is_favorite=is_favorite,
            sort_by=sort_by,
            sort_order=sort_order,
            page=page,
            page_size=page_size,
        )

    async def get_entry(self, *, entry_id: UUID, user_id: UUID) -> UserMovieEntry:
        """Return a single library entry owned by user_id or raise 404."""
        entry = await self._library_repo.get_by_id_for_user(
            entry_id=entry_id,
            user_id=user_id,
        )
        if entry is None:
            raise NotFoundError("Library entry not found")
        return entry

    async def update_entry(
        self,
        *,
        entry_id: UUID,
        user_id: UUID,
        status: MediaStatus | UNSET = UNSET,
        is_favorite: bool | UNSET = UNSET,
        personal_rating: int | None | UNSET = UNSET,
        watched_at: datetime | None | UNSET = UNSET,
        note: str | None | UNSET = UNSET,
    ) -> UserMovieEntry:
        """Apply partial updates to a user's library entry while enforcing domain invariants"""
        entry = await self._library_repo.get_by_id_for_user(
            entry_id=entry_id,
            user_id=user_id,
        )
        if entry is None:
            raise NotFoundError("Library entry not found")

        next_status = MediaStatus(entry.status) if status is UNSET else status
        next_rating = entry.personal_rating if personal_rating is UNSET else personal_rating

        if (
            next_status is MediaStatus.WATCHLIST
            and personal_rating is not UNSET
            and personal_rating is not None
        ):
            raise BadRequestError("Personal rating can only be set for watched movies")

        if next_status is MediaStatus.WATCHLIST:
            next_rating = None
            entry.watched_at = None
        else:
            self._validate_rating_invariant(status=next_status, personal_rating=next_rating)
            if watched_at is not UNSET:
                entry.watched_at = watched_at
            elif entry.watched_at is None:
                entry.watched_at = datetime.now(UTC)

        entry.status = next_status.value
        entry.personal_rating = next_rating

        if is_favorite is not UNSET:
            entry.is_favorite = is_favorite
        if note is not UNSET:
            entry.note = note

        await self._session.commit()
        await self._invalidate_user_caches(user_id)

        reloaded = await self._library_repo.get_by_id_for_user(
            entry_id=entry.id,
            user_id=user_id,
        )
        if reloaded is None:
            raise RuntimeError(f"Updated library entry {entry.id} could not be reloaded")
        return reloaded

    async def delete_entry(self, *, entry_id: UUID, user_id: UUID) -> None:
        """Delete a library entry owned by user_id or raise 404 (prevents BOLA)"""
        deleted = await self._library_repo.delete_for_user(
            entry_id=entry_id,
            user_id=user_id,
        )
        if not deleted:
            raise NotFoundError("Library entry not found")
        await self._session.commit()
        await self._invalidate_user_caches(user_id)

    @staticmethod
    def _validate_rating_invariant(
        *,
        status: MediaStatus,
        personal_rating: int | None,
    ) -> None:
        """Enforce rating bounds and status requirement before hitting PostgreSQL constraints"""
        if personal_rating is None:
            return
        if not (1 <= personal_rating <= 10):
            raise BadRequestError("Personal rating must be between 1 and 10")
        if status is not MediaStatus.WATCHED:
            raise BadRequestError("Personal rating can only be set for watched movies")

    async def _invalidate_user_caches(self, user_id: UUID) -> None:
        """Invalidate cached user analytics and recommendations after a committed write"""
        if self._stats_cache is not None:
            await self._stats_cache.invalidate(user_id)
        if self._recommendation_cache is not None:
            await self._recommendation_cache.invalidate(user_id)
