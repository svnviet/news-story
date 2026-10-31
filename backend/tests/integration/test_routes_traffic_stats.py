from datetime import datetime, timedelta, timezone

import mongomock
from tests.api_client import build_test_client

VN = timezone(timedelta(hours=7))
TODAY = datetime.now(VN).strftime("%Y-%m-%d")


def event(visitor, ev="pv", **kw):
    return {"at": datetime.now(timezone.utc).replace(tzinfo=None), "day": TODAY, "event": ev, "visitor_id": visitor,
            "session_id": "s" + visitor, "path": "/tin-a", "ref_class": "google", "ua_kind": "browser", "webdriver": False,
            "active_s": 0, "max_scroll": 0, "interactions": 0, "country": "VN", **kw}


def hit(ua_class, path="/tin-a", bot_name=None, kind="page", ip="ip1", ua="UA"):
    return {"at": datetime.now(timezone.utc).replace(tzinfo=None), "day": TODAY, "path": path, "ua_class": ua_class,
            "bot_name": bot_name, "ref_class": "direct", "country": "VN", "kind": kind, "ip_hash": ip, "ua": ua}


def test_traffic_stats_separates_humans_unengaged_and_bots():
    db = mongomock.MongoClient().db
    db.traffic_events.insert_many([
        event("human0000001"), event("human0000001", "engage", active_s=12, max_scroll=80, interactions=4),
        event("idle00000001"), event("idle00000001", "engage", active_s=0.5),
        event("headless0001", webdriver=True), event("headless0001", "engage", interactions=9),
        event("crawler00001", ua_kind="bot"),
    ])
    db.traffic_hits.insert_many([
        hit("browser"), hit("search_bot_verified", "/robots.txt", "googlebot"), hit("search_bot_verified", "/tin-a", "googlebot"),
        hit("search_bot_fake", "/tin-a", "googlebot"), hit("ai_crawler"),
        hit("browser", "/static/app.css", kind="asset"),  # not a page: must not count as a hit
        hit("browser", "/tin-b", ip="ip2", ua="Real"), hit("browser", "/static/app.css", kind="asset", ip="ip2", ua="Real"),
    ])
    client, _ = build_test_client(db)

    body = client.get("/story-intelligence/traffic-stats?days=3").json()

    assert body["visitors"] == {"human": 1, "unengaged": 1, "bot": 2, "total": 4}
    assert body["human_pageviews"] == 1
    assert body["referrers"] == {"google": 1}
    assert body["top_pages"] == [{"path": "/tin-a", "pageviews": 1, "visitors": 1}]
    assert body["google"]["verified_hits"] == 2 and body["google"]["fake_hits"] == 1
    assert body["google"]["robots_fetches"] == 1
    assert body["google"]["organic_human_visitors"] == 1
    assert body["daily"][-1]["day"] == TODAY and body["daily"][-1]["human_visitors"] == 1
    assert body["coverage"] == {"browser_hits": 2, "pageview_events": 4}
    # ip1 fetched a page and an asset, ip2 too; only a page-only visitor would be suspicious
    assert body["browser_log_signal"]["with_assets"] == {"visitors": 2, "pages": 2}
    assert body["browser_log_signal"]["page_only"] == {"visitors": 0, "pages": 0}


def test_traffic_stats_is_empty_not_an_error_without_data():
    client, _ = build_test_client(mongomock.MongoClient().db)
    body = client.get("/story-intelligence/traffic-stats").json()
    assert body["visitors"]["total"] == 0 and len(body["daily"]) == 7
