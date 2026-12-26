"""Traffic Stats endpoint -- real readers vs bots and Google crawl activity,
read from the raw collections news-collection's web app records. See
services/traffic_stats_service.py."""

from fastapi import APIRouter, Query
from services.traffic_stats_service import MAX_DAYS, TrafficStatsService

from .responses import MongoJSONResponse


def create_traffic_stats_router(db) -> APIRouter:
    router = APIRouter()
    service = TrafficStatsService(db)
    service.snapshots.ensure_indexes()  # the API process does not run the global ensure_indexes

    @router.get("/story-intelligence/traffic-stats")
    def traffic_stats(days: int = Query(7, ge=0, le=MAX_DAYS)):
        return MongoJSONResponse(service.snapshot(days))

    return router
