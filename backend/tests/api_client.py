"""Shared FastAPI TestClient wiring for API-layer tests, independent of the
news-collection Flask app (see test_flask_dashboard.py's own double for
that). Mounts story_intelligence's own routers directly against a
mongomock database so route handlers can be exercised without a live
Mongo."""

from api import create_router
from api.responses import MongoJSONResponse
from api.routes_cluster_categories import create_cluster_categories_router
from api.routes_dashboard import create_dashboard_router
from api.routes_google_trends import create_google_trends_router
from api.routes_system_stats import create_system_stats_router
from api.routes_traffic_stats import create_traffic_stats_router
from api.routes_video import create_video_router
from fastapi import FastAPI, Request
from fastapi.testclient import TestClient
from services.story_api_services import StoryApiServices
from settings.exceptions import StoryIntelligenceError


def build_test_client(db, pipeline=None):
    pipeline = pipeline or StoryApiServices(db)
    api = FastAPI()

    @api.exception_handler(StoryIntelligenceError)
    def handle_not_found(request: Request, exc: StoryIntelligenceError):
        return MongoJSONResponse(
            {"detail": str(exc) or type(exc).__name__}, status_code=404
        )

    api.include_router(create_router(pipeline))
    api.include_router(create_dashboard_router(pipeline))
    api.include_router(create_system_stats_router(db))
    api.include_router(create_traffic_stats_router(db))
    api.include_router(create_cluster_categories_router(db))
    api.include_router(create_video_router(pipeline, db))
    api.include_router(create_google_trends_router(pipeline.google_trends))
    return TestClient(api), pipeline
