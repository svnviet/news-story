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
    """Avoids a real Anthropic API call in this offline route test -- see
    test_pipeline.py's identical double for fact-content coverage."""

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
                    value="thông tin ban đầu",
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


def test_get_script_plan_returns_latest_for_cluster():
    db, pipeline, result = _seeded_pipeline()
    client, _ = build_test_client(db, pipeline)

    generated = client.post(
        f"/story-intelligence/clusters/{result['cluster_id']}/script-plan/generate"
    )
    response = client.get(
        f"/story-intelligence/clusters/{result['cluster_id']}/script-plan"
    )

    assert response.status_code == 200
    body = response.json()
    assert body["cluster_id"] == result["cluster_id"]
    assert body["script_plan_id"] == generated.json()["script_plan_id"]


def test_get_script_plan_404_when_none_generated():
    db = mongomock.MongoClient().db
    ensure_indexes(db)
    client, _ = build_test_client(db)

    response = client.get("/story-intelligence/clusters/no-such-cluster/script-plan")

    assert response.status_code == 404


def test_generate_script_plan_endpoint_returns_plan():
    db, pipeline, result = _seeded_pipeline()
    client, _ = build_test_client(db, pipeline)

    response = client.post(
        f"/story-intelligence/clusters/{result['cluster_id']}/script-plan/generate"
    )

    assert response.status_code == 200
    body = response.json()
    assert body["cluster_id"] == result["cluster_id"]
    assert body["status"] in ("READY_FOR_WRITER", "NEEDS_REVIEW", "INSUFFICIENT")


def test_generate_script_plan_uses_requested_template():
    db, pipeline, result = _seeded_pipeline()
    client, _ = build_test_client(db, pipeline)

    response = client.post(
        f"/story-intelligence/clusters/{result['cluster_id']}/script-plan/generate",
        params={"template_id": "long-news"},
    )

    assert response.status_code == 200
    assert response.json()["template_id"] == "long-news"


def test_generate_script_plan_404_when_no_fact_sheet():
    db = mongomock.MongoClient().db
    ensure_indexes(db)
    client, _ = build_test_client(db)

    response = client.post(
        "/story-intelligence/clusters/no-such-cluster/script-plan/generate"
    )

    assert response.status_code == 404
