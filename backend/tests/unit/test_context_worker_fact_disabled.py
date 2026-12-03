from types import SimpleNamespace

import mongomock
from pipeline.context.worker import ContextWorker
from repositories import ensure_indexes


class _CapturingFacts:
    def __init__(self):
        self.seen = None

    def generate(self, cluster, items, force=False):
        self.seen = [str(item["_id"]) for item in items]
        return {"_id": "sheet", "revision": 1, "status": "draft"}


def test_members_with_facts_switched_off_write_nothing_into_the_fact_sheet():
    db = mongomock.MongoClient().db
    ensure_indexes(db)
    db.story_clusters.insert_one(
        {"cluster_id": "c1", "status": "developing",
         "clustering": {"fact_disabled_source_item_ids": ["straggler"]}}
    )
    db.context_jobs.insert_one({"cluster_id": "c1", "status": "pending", "attempts": 0})
    facts = _CapturingFacts()
    worker = ContextWorker(db, facts_service=facts)
    worker.memberships = SimpleNamespace(
        list_for_cluster=lambda cluster_id, include_items=True: [{"_id": "a"}, {"_id": "b"}, {"_id": "straggler"}]
    )
    worker.snapshots = SimpleNamespace(get=lambda item: "", clean_text=lambda text: "")

    assert worker.run(limit=1)["completed"] == 1
    assert facts.seen == ["a", "b"]


def test_a_cluster_without_switched_off_members_passes_every_member():
    db = mongomock.MongoClient().db
    ensure_indexes(db)
    db.story_clusters.insert_one({"cluster_id": "c1", "status": "developing"})
    db.context_jobs.insert_one({"cluster_id": "c1", "status": "pending", "attempts": 0})
    facts = _CapturingFacts()
    worker = ContextWorker(db, facts_service=facts)
    worker.memberships = SimpleNamespace(list_for_cluster=lambda cluster_id, include_items=True: [{"_id": "a"}, {"_id": "b"}])
    worker.snapshots = SimpleNamespace(get=lambda item: "", clean_text=lambda text: "")
    worker.run(limit=1)
    assert facts.seen == ["a", "b"]
