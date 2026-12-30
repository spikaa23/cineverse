from typing import Annotated

from fastapi import APIRouter, Query

from app.api.dependencies import CurrentUserDep, RecommendationServiceDep
from app.api.v1.movies import LanguageQuery
from app.api.v1.schemas.recommendations import RecommendationsResponse
from app.services.recommendations import DEFAULT_RECOMMENDATIONS_LIMIT

router = APIRouter(prefix="/recommendations", tags=["recommendations"])


@router.get("", response_model=RecommendationsResponse)
async def get_my_recommendations(
    current_user: CurrentUserDep,
    recommendation_service: RecommendationServiceDep,
    limit: Annotated[
        int,
        Query(ge=1, le=20, description="Maximum number of recommended movies to return (1..20)"),
    ] = DEFAULT_RECOMMENDATIONS_LIMIT,
    language: LanguageQuery = "en-US",
) -> RecommendationsResponse:
    """Return personalized movie recommendations based on the user's library taste profile"""
    result = await recommendation_service.get_recommendations(
        user_id=current_user.id,
        limit=limit,
        language=language,
    )
    return RecommendationsResponse.from_domain(result)
