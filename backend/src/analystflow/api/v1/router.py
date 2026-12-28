"""Versioned `/api/v1` router foundation."""

from fastapi import APIRouter

from analystflow.api.v1.ai import ai_router
from analystflow.api.v1.analytical import analytical_router
from analystflow.api.v1.datasets import datasets_router
from analystflow.api.v1.me import me_router
from analystflow.api.v1.preprocessing import preprocessing_router
from analystflow.api.v1.profiling import profiling_router
from analystflow.api.v1.projects import projects_router
from analystflow.api.v1.workflows import workflows_router
from analystflow.api.v1.workspaces import workspaces_router

api_v1_router = APIRouter(prefix="/api/v1", tags=["v1"])
api_v1_router.include_router(me_router)
api_v1_router.include_router(workspaces_router)
api_v1_router.include_router(projects_router)
api_v1_router.include_router(datasets_router)
api_v1_router.include_router(profiling_router)
api_v1_router.include_router(preprocessing_router)
api_v1_router.include_router(analytical_router)
api_v1_router.include_router(ai_router)
api_v1_router.include_router(workflows_router)
