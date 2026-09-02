from datetime import datetime, timezone

import mongomock
from job_worker import MANUAL_PRIORITY
from pipeline.facts.fact_sheet_service import FactSheetService
from pipeline.facts.local_fact_extractor import (
    ClusterFactExtraction,
    EvidenceCitation,
    FactCandidate,
)
from pipeline.story_pipeline_worker import StoryPipelineWorker
from repositories import FactSheetRepository, ensure_indexes
from services.scheduled_job_submitter import ScheduledJobSubmitter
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
                    subject="Hà Nội",
                    predicate="công bố",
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


def _setup():
    db = mongomock.MongoClient().db
    ensure_indexes(db)
    now = datetime.now(timezone.utc)
    db.source_items.insert_one(
        {
            "_id": "a",
            "source_item_key": "a",
            "source_id": "vnexpress",
            "canonical_url": "https://example.test/a",
            "title_raw": "Hà Nội công bố dự án giao thông mới",
            "summary_raw": "Thông tin mới được công bố hôm nay.",
            "category_id": "thoi-su",
            "published_at": now,
        }
    )
    db.source_snapshots.insert_one(
        {
            "source_item_id": "a",
            "text_content": "Hà Nội công bố dự án giao thông mới.",
            "normalization": {
                "version": "extract-normalize-v1",
                "status": "valid",
                "normalized_at": now,
            },
        }
    )
    facts = FactSheetService(FactSheetRepository(db), extractor=_FakeExtractor())
    services = StoryApiServices(db, facts_service=facts)
    return db, services, StoryPipelineWorker(db, facts_service=facts)


def test_api_submits_and_only_story_pipeline_worker_processes_the_job():
    db, services, worker = _setup()
    client, _ = build_test_client(db, services)

    queued = client.post("/story-intelligence/process/a")

    assert queued.status_code == 202
    assert queued.json()["status"] == "pending"
    assert db.story_clusters.count_documents({}) == 0

    worker.process_queued_jobs(limit=1)
    completed = client.get(
        f"/story-intelligence/pipeline-jobs/{queued.json()['job_id']}"
    )

    assert completed.status_code == 200
    assert completed.json()["status"] in {"completed", "insufficient_data"}
    assert (
        db.cluster_jobs.find_one({"source_item_id": "a"})["priority"] == MANUAL_PRIORITY
    )
    cluster_id = completed.json()["cluster_id"]
    assert (
        db.verification_jobs.find_one({"cluster_id": cluster_id})["priority"]
        == MANUAL_PRIORITY
    )
    assert (
        db.context_jobs.find_one({"cluster_id": cluster_id})["priority"]
        == MANUAL_PRIORITY
    )


def test_api_and_schedule_submit_to_the_same_cluster_job():
    db, services, worker = _setup()

    services.jobs.submit_item("a")
    submitted = ScheduledJobSubmitter(db).submit_pending_items(limit=10)
    worker.process_queued_jobs(limit=10)

    assert db.cluster_jobs.count_documents({"source_item_id": "a"}) == 1
    assert submitted["queued"] == 1
    assert db.cluster_jobs.find_one({"source_item_id": "a"})["status"] == "completed"
