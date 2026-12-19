from typing import Annotated

from fastapi import APIRouter, Depends
from pydantic import BaseModel

from app.core.config import Settings, get_settings

router = APIRouter(tags=["system"])


class HealthCheckResponse(BaseModel):
    """Schema for service health check response"""

    status: str
    service: str
    version: str
    environment: str


@router.get("/health", response_model=HealthCheckResponse)
async def health_check(
    settings: Annotated[Settings, Depends(get_settings)],
) -> HealthCheckResponse:
    """Health check endpoint to verify the API is running"""
    return HealthCheckResponse(
        status="ok",
        service=settings.app_name,
        version=settings.app_version,
        environment=settings.environment,
    )
