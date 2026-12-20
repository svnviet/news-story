"""Smoke tests for api/routes_dashboard.py's own DashboardService-backed
routes (see test_flask_dashboard.py for the separate news-collection Flask
app's dashboard template test)."""

from datetime import datetime, timezone

import mongomock
from pipeline.facts.fact_sheet_service import FactSheetService
from pipeline.facts.local_fact_extractor import (
    ClusterFactExtraction,
    EvidenceCitation,
    FactCandidate,
)
from pipeline.story_pipeline_worker import StoryPipelineWorker
from repositories import FactSheetRepository, ensure_indexes
from services.story_api_services import StoryApiServices
from tests.api_client import build_test_client


class _FakeExtractor:
    def extract(self, evidence_units):
        if not evidence_units:
            return ClusterFactExtraction()
        unit = evidence_units[0]
        return ClusterFactExtraction(
            facts=[
                FactCandidate(
                    local_id="f1",
                    subject="Sự kiện",
                    predicate="ghi nhận",
                    value="thông tin mới",
                    sentence=unit.text,
                    citations=[
                        EvidenceCitation(
                            evidence_id=unit.evidence_id,
                            source_item_id=str(unit.source_item_id),
                            quote=unit.text,
                        )
                    ],
                )
            ]
        )


def _seeded_pipeline():
    db = mongomock.MongoClient().db
    ensure_indexes(db)
    pipeline = StoryApiServices(
        db,
        facts_service=FactSheetService(
            FactSheetRepository(db), extractor=_FakeExtractor()
        ),
    )
    db.source_items.insert_one(
        {
            "_id": "a",
            "source_item_key": "a",
            "source_id": "vnexpress",
            "canonical_url": "https://a",
            "title_raw": "Hà Nội tạm đóng tuyến đường X ngày 20/7",
            "summary_raw": "Cơ quan A tại Hà Nội thông báo tạm đóng tuyến đường X ngày 20/7",
            "category_id": "thoi-su",
            "published_at": datetime.now(timezone.utc),
        }
    )
    db.source_snapshots.insert_one(
        {
            "source_item_id": "a",
            "text_content": "Cơ quan A tại Hà Nội thông báo tạm đóng tuyến đường X ngày 20/7.",
            "normalization": {
                "version": "extract-normalize-v1",
                "status": "valid",
                "normalized_at": datetime.now(timezone.utc),
            },
        }
    )
    job = pipeline.jobs.submit_item("a")
    StoryPipelineWorker(db, facts_service=pipeline.facts).process_queued_jobs(limit=1)
    result = pipeline.jobs.get_job_status(job["job_id"])
    return db, pipeline, result


def test_dashboard_lists_processed_cluster():
    db, pipeline, result = _seeded_pipeline()
    client, _ = build_test_client(db, pipeline)

    response = client.get("/story-intelligence/dashboard")

    assert response.status_code == 200
    body = response.json()
    assert body["total_clusters"] == 1
    assert body["clusters"][0]["cluster_id"] == result["cluster_id"]
    assert body["stats"]["clusters"] == 1


def test_dashboard_total_clusters_is_not_capped_at_the_500_fetch_limit():
    """Regression: DashboardService.list_clusters used to derive
    total_clusters from len(clusters) on a list already fetched with
    limit=500, so any filter matching >= 500 clusters always reported
    exactly 500 -- reproduced live on date_from=2026-01-09&category=
    kinh-doanh (real total in the thousands, UI showed 500)."""
    db = mongomock.MongoClient().db
    ensure_indexes(db)
    now = datetime.now(timezone.utc)
    db.story_clusters.insert_many(
        [
            {
                "cluster_id": f"cluster-{i}",
                "status": "developing",
                "category_id": "kinh-doanh",
                "article_count": 5,
                "trend": {"score": float(i)},
                "last_activity_at": now,
            }
            for i in range(510)
        ]
    )
    pipeline = StoryApiServices(db)
    client, _ = build_test_client(db, pipeline)

    response = client.get(
        "/story-intelligence/dashboard", params={"category": "kinh-doanh"}
    )

    assert response.status_code == 200
    body = response.json()
    assert body["total_clusters"] == 510
    assert body["stats"]["clusters"] == 510
    assert body["total_pages"] == 26


def test_dashboard_hides_group_clusters_and_their_folded_members():
    """The cluster list and the cluster-group screens show disjoint data: a
    group's synthetic cluster (is_group) and the originals folded into it
    (folded_into_group_id) are not listed or counted here."""
    db = mongomock.MongoClient().db
    ensure_indexes(db)
    now = datetime.now(timezone.utc)
    base = {"status": "developing", "article_count": 5, "last_activity_at": now}
    db.story_clusters.insert_many(
        [
            {**base, "cluster_id": "plain", "trend": {"score": 1.0}},
            {**base, "cluster_id": "group_1", "is_group": True, "trend": {"score": 9.0}},
            {
                **base,
                "cluster_id": "folded",
                "folded_into_group_id": "group_1",
                "trend": {"score": 8.0},
            },
        ]
    )
    pipeline = StoryApiServices(db)
    client, _ = build_test_client(db, pipeline)

    body = client.get("/story-intelligence/dashboard").json()

    assert [c["cluster_id"] for c in body["clusters"]] == ["plain"]
    assert body["total_clusters"] == 1
    assert body["stats"]["clusters"] == 1
    assert body["stats"]["developing"] == 1


def test_dashboard_min_articles_filters_out_smaller_clusters():
    db, pipeline, result = _seeded_pipeline()
    client, _ = build_test_client(db, pipeline)

    response = client.get("/story-intelligence/dashboard", params={"min_articles": 2})

    assert response.status_code == 200
    assert response.json()["total_clusters"] == 0

    response = client.get("/story-intelligence/dashboard", params={"min_articles": 1})

    assert response.status_code == 200
    body = response.json()
    assert body["total_clusters"] == 1
    assert body["clusters"][0]["cluster_id"] == result["cluster_id"]


def test_cluster_detail_includes_fact_sheet_and_video_job():
    db, pipeline, result = _seeded_pipeline()
    client, _ = build_test_client(db, pipeline)
    pipeline.video_jobs.set_draft(result["cluster_id"], {"headline": "preview"})

    response = client.get(f"/story-intelligence/clusters/{result['cluster_id']}/detail")

    assert response.status_code == 200
    body = response.json()
    assert body["cluster"]["cluster_id"] == result["cluster_id"]
    assert body["fact_sheet"]["cluster_id"] == result["cluster_id"]
    assert body["video_job"]["status"] == "DRAFT"


def test_gov_cluster_detail_lists_the_articles_of_its_member_clusters():
    db, pipeline, result = _seeded_pipeline()
    client, _ = build_test_client(db, pipeline)
    member_id = result["cluster_id"]
    db.story_clusters.insert_one(
        {"cluster_id": "gov-1", "canonical_title": "Văn bản", "origin": "gov", "is_group": True,
         "member_cluster_ids": [member_id], "status": "developing", "article_count": 1}
    )

    body = client.get("/story-intelligence/clusters/gov-1/detail").json()

    # the gov cluster owns no articles; they come from the member cluster and are tagged with it
    assert body["memberships"], "member cluster articles must be listed"
    assert all(m["via_cluster_id"] == member_id for m in body["memberships"])
    own = client.get(f"/story-intelligence/clusters/{member_id}/detail").json()
    assert all("via_cluster_id" not in m for m in own["memberships"])


def test_cluster_detail_404_for_missing_cluster():
    db, pipeline, _ = _seeded_pipeline()
    client, _ = build_test_client(db, pipeline)

    response = client.get("/story-intelligence/clusters/does-not-exist/detail")

    assert response.status_code == 404


def test_google_trends_review_reports_ranking_impact_and_cluster_link():
    db, pipeline, result = _seeded_pipeline()
    client, _ = build_test_client(db, pipeline)
    cluster_id = result["cluster_id"]
    db.story_clusters.update_one(
        {"cluster_id": cluster_id},
        {"$set": {
            "trend": {
                "organic_score": 60,
                "google_trends_score": 90,
                "google_trends_weight": 0.3,
                "score": 69,
                "level": "trending",
                "score_version": "trend-v2-google",
            },
            "google_trends": {"signal_score": 90},
        }},
    )
    db.google_trend_matches.insert_one(
        {
            "trend_id": "trend-1",
            "cluster_id": cluster_id,
            "keyword": "đóng đường Hà Nội",
            "geo": "VN",
            "match_score": 0.9,
            "matched_terms": ["hà nội", "đóng đường"],
            "traffic_value": 10_000,
            "active": True,
            "matched_at": datetime.now(timezone.utc),
        }
    )

    response = client.get("/story-intelligence/google-trends/review")

    assert response.status_code == 200
    body = response.json()
    assert body["summary"]["matches"] == 1
    assert body["rows"][0]["ranking_impact"] == 9
    assert body["rows"][0]["cluster_id"] == cluster_id
    assert "trends.google.com" in body["rows"][0]["google_trends_url"]


def test_jobs_errors_and_requeue_round_trip():
    db, pipeline, _ = _seeded_pipeline()
    client, _ = build_test_client(db, pipeline)
    inserted = db.cluster_jobs.insert_one(
        {
            "source_item_id": "b",
            "status": "failed",
            "last_error": "boom",
            "attempts": 1,
            "queued_at": datetime.now(timezone.utc),
            "finished_at": datetime.now(timezone.utc),
        }
    )
    job = {"_id": inserted.inserted_id}

    errors = client.get("/story-intelligence/jobs/errors")
    assert errors.status_code == 200
    assert any(
        row["queue"] == "cluster_jobs" and row["error"] == "boom"
        for row in errors.json()
    )

    requeued = client.post(
        f"/story-intelligence/jobs/cluster_jobs/{job['_id']}/requeue"
    )
    assert requeued.status_code == 200
    assert db.cluster_jobs.find_one({"_id": job["_id"]})["status"] == "pending"
