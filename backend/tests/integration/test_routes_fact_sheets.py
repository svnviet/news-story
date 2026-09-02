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


def test_get_sheet_returns_404_for_missing_sheet():
    db, pipeline, _ = _seeded_pipeline()
    client, _ = build_test_client(db, pipeline)

    response = client.get("/fact-sheets/000000000000000000000000")

    assert response.status_code == 404


def test_edit_fact_persists_change_through_repository():
    db, pipeline, result = _seeded_pipeline()
    client, _ = build_test_client(db, pipeline)
    sheet = db.fact_sheets.find_one({"cluster_id": result["cluster_id"]})
    all_facts = sheet["confirmed_facts"] + sheet["single_source_facts"]
    assert all_facts, "fixture should have produced at least one fact"
    fact_id = all_facts[0]["fact_id"]

    fetched = client.get(f"/fact-sheets/{sheet['_id']}")
    assert fetched.status_code == 200

    edited = client.patch(
        f"/fact-sheets/{sheet['_id']}/facts/{fact_id}", json={"value": "giá trị đã sửa"}
    )
    assert edited.status_code == 200

    persisted = db.fact_sheets.find_one({"_id": sheet["_id"]})
    persisted_facts = persisted["confirmed_facts"] + persisted["single_source_facts"]
    assert (
        next(fact for fact in persisted_facts if fact["fact_id"] == fact_id)["value"]
        == "giá trị đã sửa"
    )


def test_edit_fact_returns_404_for_missing_sheet():
    db, pipeline, _ = _seeded_pipeline()
    client, _ = build_test_client(db, pipeline)

    response = client.patch(
        "/fact-sheets/000000000000000000000000/facts/fact_001", json={"value": "x"}
    )

    assert response.status_code == 404
