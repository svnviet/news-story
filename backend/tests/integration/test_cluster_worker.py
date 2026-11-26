from datetime import datetime, timezone

import mongomock
from pipeline.clustering.worker import ClusterWorker
from pipeline.context.worker import ContextWorker
from pipeline.facts.fact_sheet_service import FactSheetService
from pipeline.facts.local_fact_extractor import (
    ClusterFactExtraction,
    EvidenceCitation,
    FactCandidate,
)
from pipeline.verification.worker import VERIFICATION_VERSION, VerificationWorker
from repositories import FactSheetRepository, ensure_indexes


class _FakeExtractor:
    """Avoids a real Anthropic API call in this offline integration test --
    fact-content correctness is covered by test_fact_sheet.py; this test only
    exercises the job-queue plumbing around FactSheetService.generate()."""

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
                    value="dự án giao thông mới",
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


def test_cluster_worker_processes_only_normalized_item():
    db = mongomock.MongoClient().db
    ensure_indexes(db)
    now = datetime.now(timezone.utc)
    db.source_items.insert_one(
        {
            "_id": "item-1",
            "source_item_key": "key-1",
            "source_id": "dantri",
            "canonical_url": "https://example.test/article",
            "title_raw": "Hà Nội công bố dự án giao thông mới",
            "summary_raw": "Dự án giao thông được công bố trong sáng nay.",
            "category_id": "thoi-su",
            "published_at": now,
        }
    )
    db.source_snapshots.insert_one(
        {
            "source_item_id": "key-1",
            "normalization": {"version": "extract-normalize-v1", "status": "valid"},
        }
    )
    db.cluster_jobs.insert_one(
        {
            "source_item_id": "item-1",
            "source_item_key": "key-1",
            "normalization_version": "extract-normalize-v1",
            "status": "pending",
            "attempts": 0,
            "queued_at": now,
        }
    )

    result = ClusterWorker(db).run(limit=1)

    assert result == {"completed": 1, "failed": 0, "ineligible": 0}
    assert (
        db.cluster_jobs.find_one({"source_item_id": "item-1"})["status"] == "completed"
    )
    assert (
        db.cluster_memberships.count_documents(
            {"source_item_id": "item-1", "active": True}
        )
        == 1
    )
    assert db.story_clusters.count_documents({}) == 1
    assert db.verification_jobs.count_documents({"status": "pending"}) == 1

    verified = VerificationWorker(db).run(limit=1)
    assert verified["completed"] == 1
    assert db.context_jobs.count_documents({"status": "pending"}) == 1
    assert (
        db.story_clusters.find_one({})["verification_version"] == VERIFICATION_VERSION
    )
    assert (
        db.source_items.find_one({"_id": "item-1"})["content_intelligence"]["version"]
        == VERIFICATION_VERSION
    )

    facts_service = FactSheetService(
        FactSheetRepository(db), extractor=_FakeExtractor()
    )
    context = ContextWorker(db, facts_service=facts_service).run(limit=1)
    assert context["completed"] + context["insufficient_data"] == 1
    assert db.fact_sheets.count_documents({}) == 1


def test_verification_stops_low_cohesion_cluster_before_context():
    db = mongomock.MongoClient().db
    ensure_indexes(db)
    now = datetime.now(timezone.utc)
    articles = [
        ("a", "Người dân vùng lũ Mường Than trở về nhà"),
        ("b", "Phường Bình Tân thưởng khu phố vận động khám sức khỏe"),
    ]
    for identifier, title in articles:
        db.source_items.insert_one(
            {
                "_id": identifier,
                "source_item_key": identifier,
                "source_id": identifier,
                "canonical_url": f"https://example.test/{identifier}",
                "title_raw": title,
                "summary_raw": "",
                "category_id": "thoi-su",
                "published_at": now,
            }
        )
        db.cluster_memberships.insert_one(
            {
                "cluster_id": "bad-cluster",
                "source_item_id": identifier,
                "source_id": identifier,
                "active": True,
            }
        )
    db.story_clusters.insert_one(
        {
            "cluster_id": "bad-cluster",
            "canonical_title": articles[0][1],
            "representative_item_id": "a",
            "category_id": "thoi-su",
            "status": "developing",
            "first_published_at": now,
            "last_activity_at": now,
            "trend": {"score": 0},
        }
    )
    db.verification_jobs.insert_one(
        {
            "cluster_id": "bad-cluster",
            "status": "pending",
            "attempts": 0,
            "queued_at": now,
        }
    )

    result = VerificationWorker(db).run(limit=1)

    # No review queue: the job completes, nothing is flagged, and a cluster
    # whose members share no close partner simply has no fact core, so no fact
    # sheet is requested for it and the auto-publisher skips it.
    assert result["review_required"] == 0 and result["completed"] == 1
    assert (
        db.verification_jobs.find_one({"cluster_id": "bad-cluster"})["status"]
        == "completed"
    )
    clustering = db.story_clusters.find_one({"cluster_id": "bad-cluster"})["clustering"]
    assert clustering["review_required"] is False
    assert clustering["fact_core_ok"] is False
    assert len(clustering["fact_disabled_source_item_ids"]) >= 1
    assert db.context_jobs.count_documents({}) == 0
