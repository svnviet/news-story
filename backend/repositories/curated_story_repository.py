import uuid
from datetime import datetime, timezone

from pymongo import ReturnDocument


class CuratedStoryRepository:
    """Hand-curated long-form stories (~30 min): a central question, ordered
    chapters that each draw on several clusters, and the scenes written for
    them. Built by a person or Claude through the curation API; nothing here
    calls another service. Kept apart from cluster_groups on purpose: those
    are matcher proposals with their own approve/materialize lifecycle,
    which a curated story must not trigger."""

    def __init__(self, db):
        self.collection = db.curated_stories

    def ensure_indexes(self):
        self.collection.create_index("curated_id", unique=True)
        self.collection.create_index([("status", 1), ("updated_at", -1)])

    @staticmethod
    def _now():
        return datetime.now(timezone.utc)

    def create(self, document):
        now = self._now()
        story = {
            "curated_id": f"cur_{uuid.uuid4().hex}",
            "status": "draft",
            "revision": 1,
            "chapters": [],
            "scenes": [],
            **document,
            "created_at": now,
            "updated_at": now,
        }
        self.collection.insert_one(story)
        return story

    def get(self, curated_id):
        return self.collection.find_one({"curated_id": curated_id})

    def list(self, status=None, limit=50):
        query = {"status": status} if status else {}
        return list(
            self.collection.find(query, {"scenes": 0})
            .sort("updated_at", -1)
            .limit(limit)
        )

    def update(self, curated_id, changes):
        """Bumps revision so a caller can tell its copy is stale."""
        return self.collection.find_one_and_update(
            {"curated_id": curated_id},
            {"$set": {**changes, "updated_at": self._now()}, "$inc": {"revision": 1}},
            return_document=ReturnDocument.AFTER,
        )

    def delete(self, curated_id):
        return self.collection.delete_one({"curated_id": curated_id}).deleted_count
