from datetime import datetime, timezone

from .source_item_repository import mongo_id


class ClusteringFeedbackRepository:
    """Labeled clustering-pair storage for a future ML pipeline. Lives in a
    separate logical database (settings/db.py::get_db("ml")), never the
    operational one -- this is capture + storage only, nothing in this
    codebase reads it back, and it never influences
    AUTO_MERGE_THRESHOLD/CLUSTER_COHESION_THRESHOLD (settings/config.py)."""

    def __init__(self, db):
        self.collection = db.clustering_training_pairs

    def record_pairs(self, cluster_id, item_id, pair_results, label, action):
        now = datetime.now(timezone.utc)
        docs = [
            {
                "cluster_id": cluster_id,
                "action": action,
                "item_id": mongo_id(item_id),
                "member_id": mongo_id(member_id),
                "label": label,
                "features": result.model_dump(),
                "similarity_version": "clustering-similarity-v1",
                "recorded_at": now,
            }
            for member_id, result in pair_results
        ]
        if docs:
            self.collection.insert_many(docs)

    def ensure_indexes(self):
        self.collection.create_index([("cluster_id", 1), ("recorded_at", -1)])
