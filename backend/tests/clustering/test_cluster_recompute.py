from datetime import datetime, timedelta, timezone

import mongomock
from pipeline.clustering.recompute import ClusterRecomputeService
from repositories import ensure_indexes


SHARED = ("Văn phòng Chính phủ cho biết phiên họp tập trung bàn việc giải ngân vốn đầu tư công của cả nước. "
          "Các bộ ngành được yêu cầu báo cáo tiến độ từng dự án trọng điểm trước ngày cuối cùng của tháng.")


def seed(db):
    now = datetime.now(timezone.utc)
    articles = [
        (
            "a",
            "vnexpress",
            "Thủ tướng Phạm Minh Chính chủ trì phiên họp Chính phủ",
            now - timedelta(minutes=50),
        ),
        (
            "b",
            "tuoitre",
            "Thủ tướng Phạm Minh Chính yêu cầu đẩy nhanh giải ngân",
            now - timedelta(minutes=10),
        ),
    ]
    for identifier, source, title, published_at in articles:
        db.source_items.insert_one(
            {
                "_id": identifier,
                "source_item_key": identifier,
                "source_id": source,
                "canonical_url": f"https://example.test/{identifier}",
                "title_raw": title,
                "summary_raw": SHARED,
                "category_id": "thoi-su",
                "published_at": published_at,
            }
        )
        cluster_id = f"old-{identifier}"
        db.story_clusters.insert_one(
            {
                "cluster_id": cluster_id,
                "canonical_title": title,
                "category_id": "thoi-su",
                "status": "developing",
                "representative_item_id": identifier,
                "first_published_at": published_at,
                "last_activity_at": published_at,
            }
        )
        db.cluster_memberships.insert_one(
            {
                "cluster_id": cluster_id,
                "source_item_id": identifier,
                "source_id": source,
                "active": True,
            }
        )


def test_recompute_is_dry_run_by_default():
    db = mongomock.MongoClient().db
    ensure_indexes(db)
    seed(db)
    result = ClusterRecomputeService(db).run(since_hours=2, limit=10)
    assert result["mode"] == "dry-run"
    assert result["selected_articles"] == 2
    assert db.cluster_memberships.count_documents({"active": True}) == 2


def test_recompute_archives_history_and_combines_matching_articles():
    db = mongomock.MongoClient().db
    ensure_indexes(db)
    seed(db)
    result = ClusterRecomputeService(db).run(since_hours=2, limit=10, apply=True)
    active = list(db.cluster_memberships.find({"active": True}))
    assert result["status"] == "completed"
    assert len(active) == 2
    assert len({membership["cluster_id"] for membership in active}) == 1
    assert (
        db.cluster_memberships.count_documents(
            {"active": False, "removal_reason": "cluster_recompute"}
        )
        == 2
    )
    assert db.verification_jobs.count_documents({"status": "pending"}) == 1
    assert db.cluster_recompute_runs.count_documents({"run_id": result["run_id"]}) == 1
