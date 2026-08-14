from datetime import datetime, timezone

import mongomock
import requests
from bson import json_util
from fastapi import FastAPI
from fastapi.testclient import TestClient

import app as web_app
from story_intelligence import StoryPipeline
from story_intelligence.api import create_router
from story_intelligence.api.routes_dashboard import create_dashboard_router
from story_intelligence.repositories import ensure_indexes


class _FakeResponse:
    def __init__(self, status_code):
        self.status_code = status_code


def _story_api_double(database):
    """app.py's story_api() now makes real HTTP calls to story_intelligence's
    FastAPI service (story_intelligence/api/app.py) instead of importing it
    in-process. To test app.py's routes without a running server, wire the
    same routers up to the mongomock database and dispatch through FastAPI's
    in-process TestClient -- same request/response contract, no network."""
    pipeline = StoryPipeline(database)
    api = FastAPI()
    api.include_router(create_router(pipeline))
    api.include_router(create_dashboard_router(pipeline, database))
    test_client = TestClient(api)

    def call(method, path, **kwargs):
        response = test_client.request(method, path, params=kwargs.get("params"), json=kwargs.get("json"))
        if response.status_code >= 400:
            error = requests.HTTPError(f"{response.status_code} error for {path}")
            error.response = _FakeResponse(response.status_code)
            raise error
        return json_util.loads(response.text)

    return call


def test_dashboard_processes_item_and_renders_cluster(monkeypatch):
    database = mongomock.MongoClient().db
    ensure_indexes(database)
    database.source_items.insert_one(
        {
            "_id": "dashboard-item",
            "source_item_key": "dashboard-item",
            "source_id": "vnexpress",
            "canonical_url": "https://example.test/story",
            "title_raw": "Hà Nội tạm đóng tuyến đường X ngày 20/7",
            "summary_raw": "Cơ quan A thông báo tạm đóng tuyến đường X ngày 20/7.",
            "category_id": "thoi-su",
            "published_at": datetime.now(timezone.utc),
        }
    )
    monkeypatch.setattr(web_app, "db", database)
    monkeypatch.setattr(web_app, "story_api", _story_api_double(database))
    web_app.app.config.update(TESTING=True, SECRET_KEY="test")
    client = web_app.app.test_client()

    dashboard = client.get("/story-intelligence")
    assert dashboard.status_code == 200
    assert "Story Intelligence" in dashboard.get_data(as_text=True)

    processed = client.post("/story-intelligence/process/dashboard-item", follow_redirects=True)
    assert processed.status_code == 200
    page = processed.get_data(as_text=True)
    assert "Hà Nội tạm đóng tuyến đường X" in page
    assert "Fact sheet" in page

    dashboard_after = client.get("/story-intelligence").get_data(as_text=True)
    assert ">vnexpress</span>" in dashboard_after
