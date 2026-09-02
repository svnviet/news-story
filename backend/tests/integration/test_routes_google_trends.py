"""Regression: GET /trends/google returns raw MongoDB documents (ObjectId,
datetime) straight from GoogleTrendRepository.list(). Returning them
un-wrapped crashes FastAPI's default jsonable_encoder (it doesn't know how
to serialize ObjectId) -- every other route in this API wraps in
MongoJSONResponse for exactly this reason (see e.g.
routes_video.py::list_channels). mongomock-only tests of the service/
repository layer never catch this, since they never go through FastAPI's
response serialization at all."""

from datetime import datetime, timezone

import mongomock

from repositories import ensure_indexes
from tests.api_client import build_test_client


def test_list_google_trends_serializes_object_ids_without_error():
    db = mongomock.MongoClient().db
    ensure_indexes(db)
    db.google_trends.insert_one(
        {
            "geo": "VN",
            "keyword": "Bão số 5",
            "keyword_key": "bao so 5",
            "trend_id": "abc123",
            "approx_traffic_value": 5000,
            "started_at": datetime.now(timezone.utc),
            "active": True,
            "first_seen_at": datetime.now(timezone.utc),
            "last_seen_at": datetime.now(timezone.utc),
            "updated_at": datetime.now(timezone.utc),
        }
    )
    client, _pipeline = build_test_client(db)

    response = client.get("/trends/google", params={"geo": "VN"})

    assert response.status_code == 200
    body = response.json()
    assert len(body) == 1
    assert body[0]["keyword"] == "Bão số 5"
    assert "$oid" in body[0]["_id"]


def test_sync_google_trends_serializes_response_without_error(monkeypatch):
    db = mongomock.MongoClient().db
    ensure_indexes(db)
    client, pipeline = build_test_client(db)
    monkeypatch.setattr(pipeline.google_trends.client, "fetch_trending", lambda geo: [])

    response = client.post("/trends/google/sync", params={"geo": "VN"})

    assert response.status_code == 200
    assert response.json()["geo"] == "VN"
    assert response.json()["count"] == 0
