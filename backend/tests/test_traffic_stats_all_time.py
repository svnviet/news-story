from datetime import datetime, timedelta, timezone

import mongomock

from services.traffic_stats_service import MAX_DAYS, VN_TZ, TrafficStatsService


def _day(ago):
    return (datetime.now(VN_TZ).date() - timedelta(days=ago)).isoformat()


def _service(oldest_days_ago):
    db = mongomock.MongoClient().db
    db.traffic_events.insert_one({"day": _day(oldest_days_ago), "visitor_id": "v1", "event": "pv", "ua_kind": "browser", "active_s": 10, "max_scroll": 50, "interactions": 1, "path": "/"})
    db.traffic_hits.insert_one({"day": _day(2), "kind": "page", "ua_class": "browser", "path": "/"})
    return TrafficStatsService(db)


def test_zero_days_covers_everything_even_beyond_90_days():
    out = _service(200).snapshot(0)
    assert out["all_time"] is True
    assert out["days"] == 201 > MAX_DAYS
    assert out["daily"][0]["day"] == _day(200)
    assert out["visitors"]["human"] == 1


def test_fixed_window_is_unchanged_and_capped():
    out = _service(200).snapshot(500)
    assert out["all_time"] is False and out["days"] == MAX_DAYS
    assert out["visitors"]["human"] == 0  # the visit is older than the window


def test_all_time_with_no_data_is_one_empty_day():
    out = TrafficStatsService(mongomock.MongoClient().db).snapshot(0)
    assert out["days"] == 1 and out["visitors"]["total"] == 0


def test_window_is_computed_once_per_day_then_served_from_the_db():
    service = _service(3)
    calls = []
    real = service._compute
    service._compute = lambda days: calls.append(days) or real(days)

    first = service.snapshot(30)
    # new data arrives, and even a fresh service instance (no memory cache)
    service.db.traffic_events.insert_one({"day": _day(0), "visitor_id": "v2", "event": "pv", "ua_kind": "browser", "active_s": 10, "max_scroll": 50, "interactions": 1, "path": "/"})
    again = TrafficStatsService(service.db).snapshot(30)

    assert calls == [30]
    assert again["visitors"]["human"] == first["visitors"]["human"] == 1
    assert again["snapshot_day"] == _day(0)


def test_a_new_day_recomputes():
    service = _service(3)
    service.snapshot(30)
    stale = service.snapshots.collection.find_one({})
    service.snapshots.collection.update_one({"_id": stale["_id"]}, {"$set": {"day": _day(1)}})
    service.db.traffic_events.insert_one({"day": _day(0), "visitor_id": "v2", "event": "pv", "ua_kind": "browser", "active_s": 10, "max_scroll": 50, "interactions": 1, "path": "/"})
    assert TrafficStatsService(service.db).snapshot(30)["visitors"]["human"] == 2


def test_today_window_is_live_and_not_stored():
    service = _service(3)
    service.snapshot(1)
    assert service.snapshots.collection.count_documents({}) == 0
