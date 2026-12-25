from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, Query, status

from app.api.dependencies import CurrentUserDep, LibraryServiceDep
from app.api.v1.schemas.library import (
    AddLibraryEntryRequest,
    LibraryEntryResponse,
    PaginatedLibraryResponse,
    UpdateLibraryEntryRequest,
)
from app.infrastructure.models.library import MediaStatus
from app.infrastructure.repositories.library import LibrarySortBy, SortOrder
from app.services.library import UNSET

router = APIRouter(prefix="/library", tags=["library"])


@router.post(
    "",
    response_model=LibraryEntryResponse,
    status_code=status.HTTP_201_CREATED,
)
async def add_library_entry(
    payload: AddLibraryEntryRequest,
    current_user: CurrentUserDep,
    library_service: LibraryServiceDep,
) -> LibraryEntryResponse:
    """Add a movie from TMDB to the user's personal library"""
    entry = await library_service.add_entry(
        user_id=current_user.id,
        tmdb_id=payload.tmdb_id,
        status=payload.status,
        is_favorite=payload.is_favorite,
        personal_rating=payload.personal_rating,
        watched_at=payload.watched_at,
        note=payload.note,
    )
    return LibraryEntryResponse.from_orm_model(entry)


@router.get("", response_model=PaginatedLibraryResponse)
async def list_library_entries(
    current_user: CurrentUserDep,
    library_service: LibraryServiceDep,
    watch_status: Annotated[
        MediaStatus | None,
        Query(alias="status", description="Filter by watch status ('watchlist' or 'watched')"),
    ] = None,
    is_favorite: Annotated[
        bool | None,
        Query(description="Filter by favorite flag"),
    ] = None,
    sort_by: Annotated[
        LibrarySortBy,
        Query(description="Column used to sort library entries"),
    ] = LibrarySortBy.UPDATED_AT,
    sort_order: Annotated[
        SortOrder,
        Query(description="Sort direction ('asc' or 'desc')"),
    ] = SortOrder.DESC,
    page: Annotated[
        int,
        Query(ge=1, description="1-based page number"),
    ] = 1,
    page_size: Annotated[
        int,
        Query(ge=1, le=100, description="Number of items per page (1..100)"),
    ] = 20,
) -> PaginatedLibraryResponse:
    """List the user's personal library entries with optional filtering and pagination"""
    result = await library_service.list_entries(
        user_id=current_user.id,
        status=watch_status,
        is_favorite=is_favorite,
        sort_by=sort_by,
        sort_order=sort_order,
        page=page,
        page_size=page_size,
    )
    return PaginatedLibraryResponse.build(
        items=result.items,
        total=result.total,
        page=page,
        page_size=page_size,
    )


@router.get("/{entry_id}", response_model=LibraryEntryResponse)
async def get_library_entry(
    entry_id: UUID,
    current_user: CurrentUserDep,
    library_service: LibraryServiceDep,
) -> LibraryEntryResponse:
    """Retrieve a single library entry by ID"""
    entry = await library_service.get_entry(
        entry_id=entry_id,
        user_id=current_user.id,
    )
    return LibraryEntryResponse.from_orm_model(entry)


@router.patch("/{entry_id}", response_model=LibraryEntryResponse)
async def update_library_entry(
    entry_id: UUID,
    payload: UpdateLibraryEntryRequest,
    current_user: CurrentUserDep,
    library_service: LibraryServiceDep,
) -> LibraryEntryResponse:
    """Update a library entry's status, favorite flag, rating, watched date, or note"""
    fields = payload.model_fields_set
    entry = await library_service.update_entry(
        entry_id=entry_id,
        user_id=current_user.id,
        status=payload.status if "status" in fields and payload.status is not None else UNSET,
        is_favorite=(
            payload.is_favorite
            if "is_favorite" in fields and payload.is_favorite is not None
            else UNSET
        ),
        personal_rating=payload.personal_rating if "personal_rating" in fields else UNSET,
        watched_at=payload.watched_at if "watched_at" in fields else UNSET,
        note=payload.note if "note" in fields else UNSET,
    )
    return LibraryEntryResponse.from_orm_model(entry)


@router.delete("/{entry_id}", status_code=status.HTTP_204_NO_CONTENT)
async def delete_library_entry(
    entry_id: UUID,
    current_user: CurrentUserDep,
    library_service: LibraryServiceDep,
) -> None:
    """Delete a library entry by ID"""
    await library_service.delete_entry(
        entry_id=entry_id,
        user_id=current_user.id,
    )
