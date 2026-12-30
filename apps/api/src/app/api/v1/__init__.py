from fastapi import APIRouter

from app.api.v1.auth import router as auth_router
from app.api.v1.library import router as library_router
from app.api.v1.movies import router as movies_router
from app.api.v1.recommendations import router as recommendations_router
from app.api.v1.stats import router as stats_router
from app.api.v1.system import router as system_router

api_v1_router = APIRouter()

api_v1_router.include_router(system_router)
api_v1_router.include_router(auth_router)
api_v1_router.include_router(movies_router)
api_v1_router.include_router(library_router)
api_v1_router.include_router(stats_router)
api_v1_router.include_router(recommendations_router)

__all__ = ["api_v1_router"]
