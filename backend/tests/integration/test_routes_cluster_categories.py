from datetime import datetime, timezone

import mongomock
from repositories import ensure_indexes
from services.story_api_services import StoryApiServices
from tests.api_client import build_test_client


def _client():
    db = mongomock.MongoClient().db
    ensure_indexes(db)
    now = datetime.now(timezone.utc)
    db.story_clusters.insert_many(
        [
            {
                "cluster_id": cluster_id,
                "canonical_title": f"Title {cluster_id}",
                "status": "developing",
                "category_id": "kinh-doanh",
                "article_count": 3,
                "source_count": 2,
                "trend": {"level": "normal", "score": 1.0},
                "last_activity_at": now,
            }
            for cluster_id in ("c1", "c2")
        ]
    )
    client, _ = build_test_client(db, StoryApiServices(db))
    return db, client


def test_chinh_sach_is_seeded_as_the_first_cluster_category():
    _, client = _client()

    body = client.get("/story-intelligence/cluster-categories").json()

    assert body == [
        {"category_id": "chinh-sach", "name": "Chính sách", "cluster_count": 0},
        {"category_id": "football", "name": "Bóng đá", "cluster_count": 0},
    ]


def test_assign_lists_and_removes_a_cluster_without_touching_category_id():
    db, client = _client()

    assert client.put(
        "/story-intelligence/clusters/c1/cluster-categories/chinh-sach"
    ).json()["assigned"]
    # Idempotent: a second assign neither errors nor duplicates the row.
    client.put("/story-intelligence/clusters/c1/cluster-categories/chinh-sach")

    listing = client.get(
        "/story-intelligence/cluster-categories/chinh-sach/clusters"
    ).json()
    assert listing["total"] == 1
    assert [c["cluster_id"] for c in listing["clusters"]] == ["c1"]
    assert db.story_clusters.find_one({"cluster_id": "c1"})["category_id"] == "kinh-doanh"
    assert client.get("/story-intelligence/cluster-categories").json()[0]["cluster_count"] == 1

    removed = client.delete(
        "/story-intelligence/clusters/c1/cluster-categories/chinh-sach"
    ).json()
    assert removed["removed"] is True
    assert (
        client.get("/story-intelligence/cluster-categories/chinh-sach/clusters").json()["total"]
        == 0
    )


def test_assign_rejects_unknown_cluster_or_category():
    _, client = _client()

    assert (
        client.put("/story-intelligence/clusters/missing/cluster-categories/chinh-sach").status_code
        == 404
    )
    assert (
        client.put("/story-intelligence/clusters/c1/cluster-categories/nope").status_code == 404
    )
    assert (
        client.get("/story-intelligence/cluster-categories/nope/clusters").status_code == 404
    )


def test_dashboard_marks_which_clusters_are_in_a_cluster_category():
    _, client = _client()
    client.put("/story-intelligence/clusters/c2/cluster-categories/chinh-sach")

    rows = {
        c["cluster_id"]: c["cluster_category_ids"]
        for c in client.get("/story-intelligence/dashboard").json()["clusters"]
    }

    assert rows == {"c1": [], "c2": ["chinh-sach"]}


def test_package_tells_gov_documents_from_news_and_filters_the_list():
    from repositories.cluster_category_repository import ClusterCategoryMapRepository

    db, client = _client()
    db.story_clusters.update_one(
        {"cluster_id": "c1"},
        {"$set": {"origin": "gov", "gov_document_numbers": ["53/2026/TT-NHNN"], "member_cluster_ids": ["x", "y"]}},
    )
    mapping = ClusterCategoryMapRepository(db)
    mapping.assign("c1", "chinh-sach", "gov-cluster")
    mapping.assign("c2", "chinh-sach", "policy-worker")

    everything = client.get("/story-intelligence/cluster-categories/chinh-sach/clusters").json()
    by_id = {c["cluster_id"]: c for c in everything["clusters"]}
    assert by_id["c1"]["package"] == "gov" and by_id["c1"]["gov_document_numbers"] == ["53/2026/TT-NHNN"]
    assert by_id["c1"]["member_count"] == 2 and by_id["c2"]["package"] == "rss"
    assert everything["packages"] == {"gov": 1, "group": 0, "rss": 1, "football": 0, "manual": 0}

    gov_only = client.get("/story-intelligence/cluster-categories/chinh-sach/clusters?package=gov").json()
    assert [c["cluster_id"] for c in gov_only["clusters"]] == ["c1"] and gov_only["total"] == 1

    mapping.assign("c3", "chinh-sach", "editor")
    db.story_clusters.insert_one({"cluster_id": "c3", "canonical_title": "t", "status": "developing"})
    manual = client.get("/story-intelligence/cluster-categories/chinh-sach/clusters?package=manual").json()
    assert [c["cluster_id"] for c in manual["clusters"]] == ["c3"]
