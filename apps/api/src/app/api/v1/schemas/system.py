from typing import Literal

from pydantic import BaseModel, Field


class HealthCheckResponse(BaseModel):
    """Schema for service liveness probe response"""

    status: Literal["ok"] = Field(description="Service liveness indicator")
    service: str = Field(description="Application name")
    version: str = Field(description="Deployed service semantic version")
    environment: str = Field(description="Active runtime environment")


class ReadinessCheckResponse(BaseModel):
    """Schema for service readiness probe including backing dependencies"""

    status: Literal["ready", "degraded"] = Field(description="Overall readiness state of the API")
    postgres: Literal["ok", "error"] = Field(description="PostgreSQL connectivity status")
    redis: Literal["ok", "error"] = Field(description="Redis connectivity status")
