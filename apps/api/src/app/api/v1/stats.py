from typing import Annotated

from fastapi import APIRouter, Query

from app.api.dependencies import CurrentUserDep, StatsServiceDep
from app.api.v1.schemas.stats import UserStatsResponse
from app.services.stats import DEFAULT_TOP_GENRES_LIMIT

router = APIRouter(prefix="/stats", tags=["stats"])


@router.get("", response_model=UserStatsResponse)
async def get_my_stats(
    current_user: CurrentUserDep,
    stats_service: StatsServiceDep,
    top_genres_limit: Annotated[
        int,
        Query(ge=1, le=20, description="Maximum number of top genres to return (1..20)"),
    ] = DEFAULT_TOP_GENRES_LIMIT,
) -> UserStatsResponse:
    """Return a complete analytics snapshot for the current user"""
    stats_data = await stats_service.get_user_stats(
        user_id=current_user.id,
        top_genres_limit=top_genres_limit,
    )
    return UserStatsResponse.from_domain(stats_data)
