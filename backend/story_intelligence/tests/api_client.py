"""Shared FastAPI TestClient wiring for API-layer tests, independent of the
news-collection Flask app (see test_flask_dashboard.py's own double for
that). Mounts story_intelligence's own routers directly against a
mongomock database so route handlers can be exercised without a live
Mongo/ANTHROPIC_API_KEY."""

from fastapi import FastAPI, Request
from fastapi.testclient import TestClient

from story_intelligence import StoryPipeline
from story_intelligence.api import create_router
from story_intelligence.api.responses import MongoJSONResponse
from story_intelligence.api.routes_dashboard import create_dashboard_router
from story_intelligence.api.routes_video import create_video_router
from story_intelligence.exceptions import StoryIntelligenceError


def build_test_client(db, pipeline=None):
    pipeline = pipeline or StoryPipeline(db)
    api = FastAPI()

    @api.exception_handler(StoryIntelligenceError)
    def handle_not_found(request: Request, exc: StoryIntelligenceError):
        return MongoJSONResponse({"detail": str(exc) or type(exc).__name__}, status_code=404)

    api.include_router(create_router(pipeline))
    api.include_router(create_dashboard_router(pipeline))
    api.include_router(create_video_router(pipeline, db))
    return TestClient(api), pipeline
