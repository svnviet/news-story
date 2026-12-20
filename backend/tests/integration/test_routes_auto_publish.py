"""Smoke tests for api/routes_auto_publish.py's category_id support: a
schedule item can pin a category, an unknown category_id is rejected, and
GET /categories lists the same set ScriptTemplateLoader's overlays cover."""

import asyncio

import mongomock
from api.routes_auto_publish import create_auto_publish_router
from fastapi import FastAPI
from fastapi.testclient import TestClient
from repositories import ensure_indexes


def _client():
    db = mongomock.MongoClient().db
    ensure_indexes(db)
    api = FastAPI()
    api.include_router(create_auto_publish_router(db))
    return TestClient(api), db


def test_list_categories_returns_every_overlay_category():
    client, _db = _client()

    response = client.get("/story-intelligence/auto-publish/categories")

    assert response.status_code == 200
    categories = response.json()
    assert "thoi-su" in categories
    assert "giai-tri" in categories
    assert categories == sorted(categories)


def test_create_schedule_item_with_category_id_round_trips():
    client, _db = _client()

    response = client.post(
        "/story-intelligence/auto-publish/schedules",
        json={
            "enabled": True,
            "platform": "youtube",
            "channel_id": "channel-1",
            "items": [
                {
                    "time": "08:00",
                    "template_id": "short-news",
                    "min_articles": 3,
                    "min_images": 4,
                    "category_id": "giai-tri",
                }
            ],
        },
    )

    assert response.status_code == 200
    item = response.json()["items"][0]
    assert item["category_id"] == "giai-tri"


def test_create_schedule_item_rejects_unknown_category_id():
    client, _db = _client()

    response = client.post(
        "/story-intelligence/auto-publish/schedules",
        json={
            "enabled": True,
            "platform": "youtube",
            "channel_id": "channel-1",
            "items": [
                {"time": "08:00", "category_id": "not-a-real-category"}
            ],
        },
    )

    assert response.status_code == 422


def test_schedule_item_category_id_defaults_to_none():
    client, _db = _client()

    response = client.post(
        "/story-intelligence/auto-publish/schedules",
        json={
            "enabled": True,
            "platform": "youtube",
            "channel_id": "channel-1",
            "items": [{"time": "08:00"}],
        },
    )

    assert response.status_code == 200
    assert response.json()["items"][0]["category_id"] is None


def test_run_slot_now_flags_todays_slot_and_wakes_the_worker():
    from datetime import datetime

    from api.routes_auto_publish import VN_TZ

    db = mongomock.MongoClient().db
    ensure_indexes(db)
    wakeup = asyncio.Event()
    api = FastAPI()
    api.include_router(create_auto_publish_router(db, wakeup=wakeup))
    client = TestClient(api)
    today = datetime.now(VN_TZ).date().isoformat()
    slot_id = db.auto_publish_slots.insert_one(
        {"date": today, "slot_time": "23:00", "status": "pending_selection"}
    ).inserted_id

    response = client.post(f"/story-intelligence/auto-publish/slots/{slot_id}/run-now")

    assert response.status_code == 200
    assert db.auto_publish_slots.find_one({"_id": slot_id})["run_now"] is True
    assert wakeup.is_set()


def test_run_slot_now_rejects_unknown_ineligible_and_malformed_slots():
    from datetime import datetime

    from api.routes_auto_publish import VN_TZ

    client, db = _client()
    today = datetime.now(VN_TZ).date().isoformat()
    published = db.auto_publish_slots.insert_one(
        {"date": today, "slot_time": "08:00", "status": "published"}
    ).inserted_id

    assert client.post(f"/story-intelligence/auto-publish/slots/{published}/run-now").status_code == 409
    assert client.post("/story-intelligence/auto-publish/slots/000000000000000000000000/run-now").status_code == 409
    assert client.post("/story-intelligence/auto-publish/slots/not-an-id/run-now").status_code == 404


def _failed_slot(db, cluster_id="c1", status="failed"):
    return db.auto_publish_slots.insert_one(
        {
            "date": "2026-11-07",
            "slot_time": "11:30",
            "status": status,
            "cluster_id": cluster_id,
            "last_error": "HTTPError: 500",
        }
    ).inserted_id


def test_retry_upload_puts_a_failed_slot_with_a_rendered_video_back_to_ready():
    db = mongomock.MongoClient().db
    ensure_indexes(db)
    wakeup = asyncio.Event()
    api = FastAPI()
    api.include_router(create_auto_publish_router(db, wakeup=wakeup))
    client = TestClient(api)
    db.cluster_video_jobs.insert_one(
        {"cluster_id": "c1", "status": "VIDEO_READY", "video_status": "READY"}
    )
    slot_id = _failed_slot(db)

    response = client.post(f"/story-intelligence/auto-publish/slots/{slot_id}/retry-upload")

    assert response.status_code == 200
    slot = db.auto_publish_slots.find_one({"_id": slot_id})
    assert (slot["status"], slot["run_now"], slot["last_error"]) == ("ready", True, None)
    assert wakeup.is_set()


def test_retry_upload_rejects_slots_that_cannot_be_retried():
    client, db = _client()
    db.cluster_video_jobs.insert_one(
        {"cluster_id": "c1", "status": "VIDEO_READY", "video_status": "READY"}
    )
    still_ready = _failed_slot(db, status="ready")
    no_cluster = _failed_slot(db, cluster_id=None)
    no_video = _failed_slot(db, cluster_id="never-rendered")

    for slot_id in (still_ready, no_cluster, no_video):
        response = client.post(f"/story-intelligence/auto-publish/slots/{slot_id}/retry-upload")
        assert response.status_code == 409
    assert client.post("/story-intelligence/auto-publish/slots/000000000000000000000000/retry-upload").status_code == 404
    assert client.post("/story-intelligence/auto-publish/slots/not-an-id/retry-upload").status_code == 404


def test_football_schedule_round_trips_and_is_found_by_the_worker_lookup():
    client, db = _client()
    response = client.post(
        "/story-intelligence/auto-publish/schedules",
        json={"enabled": True, "channel_id": "@tin360tt", "source": "football", "items": []},
    )
    assert response.status_code == 200
    body = response.json()
    assert body["source"] == "football" and body["items"] == []
    from repositories import AutoPublishScheduleRepository

    found = AutoPublishScheduleRepository(db).football_schedule()
    assert found["schedule_id"] == body["schedule_id"] and found["channel_id"] == "@tin360tt"


def test_schedules_default_to_the_news_source():
    client, _db = _client()
    response = client.post(
        "/story-intelligence/auto-publish/schedules",
        json={"enabled": True, "channel_id": "@c", "items": []},
    )
    assert response.json()["source"] == "news"


def test_football_schedule_rejects_items_and_needs_a_channel():
    client, _db = _client()
    base = {"enabled": True, "source": "football"}
    with_items = client.post(
        "/story-intelligence/auto-publish/schedules",
        json={**base, "channel_id": "@c", "items": [{"time": "08:00"}]},
    )
    no_channel = client.post(
        "/story-intelligence/auto-publish/schedules", json={**base, "items": []}
    )
    assert with_items.status_code == 422 and no_channel.status_code == 422
