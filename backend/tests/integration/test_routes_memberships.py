from datetime import datetime, timedelta, timezone

import mongomock
from api.routes_clusters import create_cluster_router
from api.routes_verification import create_verification_router
from fastapi import FastAPI
from fastapi.testclient import TestClient
from job_worker import MANUAL_PRIORITY
from repositories import ensure_indexes
from services.story_api_services import StoryApiServices


def _setup():
    db = mongomock.MongoClient().db
    ensure_indexes(db)
    now = datetime.now(timezone.utc)
    for item_id, title, published_at in (
        ("a", "Hà Nội công bố dự án giao thông", now),
        ("b", "Đà Nẵng khởi công bệnh viện mới", now + timedelta(hours=2)),
    ):
        db.source_items.insert_one(
            {
                "_id": item_id,
                "source_item_key": item_id,
                "source_id": item_id,
                "canonical_url": f"https://example.test/{item_id}",
                "title_raw": title,
                "summary_raw": "Thông tin mới được công bố hôm nay.",
                "category_id": "thoi-su",
                "published_at": published_at,
            }
        )
    services = StoryApiServices(db)
    # Keep this API test fully isolated from the separately configured ML DB.
    services.cluster_service.clustering_feedback = None
    first = services.cluster_service.process_source_item("a")["cluster_id"]
    second = services.cluster_service.process_source_item("b")["cluster_id"]
    assert first != second
    app = FastAPI()
    app.include_router(create_cluster_router(services))
    app.include_router(create_verification_router(services))
    return db, services, TestClient(app), first, second


def test_move_membership_restarts_source_and_target_clusters():
    db, services, client, source_cluster_id, target_cluster_id = _setup()

    response = client.post(
        f"/story-intelligence/clusters/{target_cluster_id}/memberships",
        json={"source_item_id": "a"},
    )

    assert response.status_code == 200
    jobs = list(db.verification_jobs.find({}))
    assert {job["cluster_id"] for job in jobs} == {source_cluster_id, target_cluster_id}
    assert all(
        job["force"] is True
        and job["status"] == "pending"
        and job["priority"] == MANUAL_PRIORITY
        for job in jobs
    )
    assert services.pipeline_worker_wakeup.is_set()


def test_remove_membership_restarts_its_actual_cluster():
    db, services, client, source_cluster_id, _ = _setup()

    response = client.delete(
        f"/story-intelligence/clusters/{source_cluster_id}/memberships/a"
    )

    assert response.status_code == 200
    jobs = list(db.verification_jobs.find({}))
    assert [job["cluster_id"] for job in jobs] == [source_cluster_id]
    assert jobs[0]["force"] is True
    assert services.pipeline_worker_wakeup.is_set()


def test_adding_existing_membership_is_a_noop_and_does_not_restart_pipeline():
    db, services, client, source_cluster_id, _ = _setup()

    response = client.post(
        f"/story-intelligence/clusters/{source_cluster_id}/memberships",
        json={"source_item_id": "a"},
    )

    assert response.status_code == 200
    assert db.verification_jobs.count_documents({}) == 0
    assert not services.pipeline_worker_wakeup.is_set()


def test_recalculate_verification_also_refreshes_stale_category_id():
    """Regression: a member's own category_id can be reclassified by
    news-collection after it already joined a cluster, and that only
    otherwise propagates when the same article gets reprocessed via
    process_source_item -- there was no way to fix an already-stale cluster
    short of that. The "Chạy lại kiểm tra" button (this route) is what a
    human already reaches for to fix a cluster right now, so it refreshes
    category_id/keywords/entities too instead of adding a second button."""
    db, services, client, source_cluster_id, _ = _setup()
    db.story_clusters.update_one({"cluster_id": source_cluster_id}, {"$set": {"category_id": "suc-khoe"}})
    db.source_items.update_one({"_id": "a"}, {"$set": {"category_id": "cong-nghe"}})

    response = client.post(f"/story-intelligence/clusters/{source_cluster_id}/verification/recalculate")

    assert response.status_code == 200
    assert db.story_clusters.find_one({"cluster_id": source_cluster_id})["category_id"] == "cong-nghe"


def test_recalculate_verification_clears_a_stale_permanent_review_required_flag():
    """Regression: clustering.review_required is set once at cluster
    creation (an ambiguous initial merge, see process_source_item) and
    nothing ever cleared it afterward -- this route only ever returned the
    fresh evaluate_cluster() result without persisting it, so a cluster that
    started review_required stayed permanently excluded from
    pipeline/auto_publish/selector.py's eligibility query even after being
    cleaned up and passing here. The durable VerificationWorker already
    persists this field on its own periodic pass; this route must do the
    same so a human clicking "Chạy lại kiểm tra" actually unblocks the
    cluster, not just see a misleadingly-passing response."""
    db, services, client, source_cluster_id, _ = _setup()
    db.story_clusters.update_one(
        {"cluster_id": source_cluster_id},
        {"$set": {"clustering.review_required": True, "trend_eligible": True}},
    )

    response = client.post(f"/story-intelligence/clusters/{source_cluster_id}/verification/recalculate")

    assert response.status_code == 200
    assert response.json()["passed"] is True
    cluster = db.story_clusters.find_one({"cluster_id": source_cluster_id})
    assert cluster["clustering"]["review_required"] is False


def test_merge_restarts_source_and_target_clusters():
    db, services, client, source_cluster_id, target_cluster_id = _setup()

    response = client.post(
        f"/story-clusters/{source_cluster_id}/merge",
        json={"target_cluster_id": target_cluster_id},
    )

    assert response.status_code == 200
    jobs = list(db.verification_jobs.find({}))
    assert {job["cluster_id"] for job in jobs} == {source_cluster_id, target_cluster_id}
    assert all(job["force"] is True for job in jobs)
    assert services.pipeline_worker_wakeup.is_set()
