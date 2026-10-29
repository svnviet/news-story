"""System Stats dashboard endpoint -- a read-only operational snapshot
(cluster/group/video/publication/auto-publish/job-queue counts), separate
from the editorial dashboard (routes_dashboard.py, which lists/filters
individual clusters). See services/system_stats_service.py."""

from fastapi import APIRouter
from services.system_stats_service import SystemStatsService

from .responses import MongoJSONResponse


def create_system_stats_router(db) -> APIRouter:
    router = APIRouter()
    stats_service = SystemStatsService(db)

    @router.get("/story-intelligence/system-stats")
    def system_stats():
        return MongoJSONResponse(stats_service.snapshot())

    return router
