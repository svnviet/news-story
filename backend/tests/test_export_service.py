from datetime import datetime, timedelta

import mongomock

from services.export_service import ExportService

NOW = datetime.utcnow().replace(microsecond=0)


def seed():
    db = mongomock.MongoClient().db
    for i, category in enumerate(["phap-luat", "the-gioi", "phap-luat"]):
        db.story_clusters.insert_one({
            "cluster_id": f"c{i}", "canonical_title": f"Tin {i}", "category_id": category,
            "entities": {"locations": ["Hà Nội"] if i == 0 else []},
        })
        db.fact_sheets.insert_one({
            "cluster_id": f"c{i}", "revision": 1, "updated_at": NOW + timedelta(seconds=i),
            "confirmed_facts": [], "single_source_facts": [{"fact_id": "f1", "sentence": "cũ"}],
        })
    return db


def ids(result):
    return [item["cluster_id"] for item in result["items"]]


def test_filters():
    export = ExportService(seed())
    assert ids(export.clusters_with_facts(category_id="phap-luat")) == ["c0", "c2"]
    assert ids(export.clusters_with_facts(entity="hà nội")) == ["c0"]
    assert ids(export.clusters_with_facts(fact_status="confirmed")) == []


def test_cursor_pages_then_returns_only_rebuilt_sheets():
    db = seed()
    export = ExportService(db)
    first = export.clusters_with_facts(limit=2)
    assert ids(first) == ["c0", "c1"] and first["has_more"]
    second = export.clusters_with_facts(limit=2, after=first["next_after"])
    assert ids(second) == ["c2"] and not second["has_more"]
    db.fact_sheets.insert_one({
        "cluster_id": "c0", "revision": 2, "updated_at": NOW + timedelta(seconds=9),
        "confirmed_facts": [{"fact_id": "f2", "sentence": "mới"}],
    })
    third = export.clusters_with_facts(after=second["next_after"])
    assert ids(third) == ["c0"] and third["items"][0]["facts"][0]["text"] == "mới"
    # the superseded revision is not exported from the start either
    assert ids(export.clusters_with_facts()) == ["c1", "c2", "c0"]
