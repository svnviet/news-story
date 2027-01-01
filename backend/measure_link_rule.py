"""Cluster the labelled test set with the production rule, in memory. Reads the database only.

    python measure_link_rule.py ../docs/baselines/cluster-test-set.json
"""

import json
import sys
from urllib.parse import quote

import mongomock
from bson import ObjectId

import settings  # noqa: F401  (loads .env before settings.config is read)
from clients.kie_client import KieClient
from measure_case_clustering import show
from pipeline.clustering import cluster_service, link_evidence
from pipeline.entity import vocabulary
from repositories import ClusterRepository, MembershipRepository, SourceItemRepository
from settings.config import KIE_API_KEY, KIE_URL, LINK_COMMON_SEEN
from settings.db import get_db


def run(rows, labels):
    db = mongomock.MongoClient(tz_aware=True).db
    db.source_items.insert_many([dict(row) for row in rows])
    service = cluster_service.ClusterService(
        SourceItemRepository(db), ClusterRepository(db), MembershipRepository(db))
    where = [service.process_source_item(row["_id"])["cluster_id"] for row in rows]
    return [{i for i, c in enumerate(where) if c == cluster} for cluster in dict.fromkeys(where)]


def main():
    with open(sys.argv[1], encoding="utf-8") as handle:
        cases = json.load(handle)["cases"]
    case_of = {item_id: case for case, ids in cases.items() for item_id in ids}
    db = get_db()
    kie = KieClient(KIE_URL, KIE_API_KEY, timeout=60)
    local = list(db.entity_dictionary.find({"status": {"$in": ["approved", "rejected"]}},
                                           {"_id": 0, "name": 1, "type": 1, "canonical": 1, "status": 1}))
    live = kie.reviewed_entities()
    vocabulary.configure(lambda: local + live)

    reader = object.__new__(cluster_service.ClusterService)
    from services.snapshot_service import SnapshotService
    reader.snapshots = SnapshotService(db)
    rows = list(db.source_items.find({"_id": {"$in": [ObjectId(i) for i in case_of]}}, sort=[("published_at", 1)]))
    for row in rows:
        row["content_text"] = row.get("content_text") or reader.snapshots.clean_text(reader.snapshots.get(row))
    labels = [case_of[str(row["_id"])] for row in rows]

    from pipeline.preprocessing import VietnameseNormalizer
    normalizer, names = VietnameseNormalizer(), set()
    for row in rows:
        text = f"{row.get('title_raw')}. {row.get('summary_raw') or ''}. {(row['content_text'] or '')[:3000]}"
        entities = normalizer.normalize(text).entities
        names |= set(entities.people + entities.organizations)
    common = set()
    for name in names:
        hits = kie._call(f"/v1/entities?limit=200&q={quote(name)}")
        if max((r.get("count", 0) for r in hits if r.get("name") == name), default=0) > LINK_COMMON_SEEN:
            common.add(name)
    link_evidence.configure(lambda: common)
    print("articles", len(rows), "| common names", len(common), "| cases:", ", ".join(dict.fromkeys(labels)))

    show("new rule, one article at a time", run(rows, labels), labels)
    threshold = cluster_service.NEAR_DUPLICATE_TITLE
    cluster_service.NEAR_DUPLICATE_TITLE = 2.0
    show("same, without the republished-headline link", run(rows, labels), labels)
    cluster_service.NEAR_DUPLICATE_TITLE = threshold


if __name__ == "__main__":
    main()
