from fastapi import APIRouter

from .routes_clusters import create_cluster_router
from .routes_fact_sheets import create_fact_sheet_router
from .routes_script_plans import create_script_plan_router


def create_router(pipeline) -> APIRouter:
    router = APIRouter()
    router.include_router(create_cluster_router(pipeline))
    router.include_router(create_fact_sheet_router(pipeline))
    router.include_router(create_script_plan_router(pipeline))
    return router
