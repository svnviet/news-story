from datetime import datetime

from bson import ObjectId
from bson.errors import InvalidId

_MIN_DATE = datetime.min


def mongo_id(value):
    if isinstance(value, ObjectId):
        return value
    try:
        return ObjectId(value)
    except (TypeError, ValueError, InvalidId):
        return value


class SourceItemRepository:
    def __init__(self, db):
        self.collection = db.source_items

    def get(self, item_id):
        return self.collection.find_one({"_id": mongo_id(item_id)})

    def list_unclustered(self, memberships, limit=100):
        """Select recent unclustered items fairly across publishers.

        A single global date sort lets a large/fresher publisher monopolize
        every batch and can permanently starve sources with an older backlog.
        Each round therefore takes at most one item per source.
        """
        limit = max(1, limit)
        assigned = self._resolved_ids(memberships)
        source_ids = sorted(value for value in self.collection.distinct("source_id") if value)
        queues = {
            source_id: list(
                self.collection.find({"source_id": source_id, "_id": {"$nin": assigned}}).sort("published_at", -1).limit(limit)
            )
            for source_id in source_ids
        }
        # Start with the source whose next item is freshest, then round-robin.
        source_ids.sort(
            key=lambda source_id: queues[source_id][0].get("published_at") if queues[source_id] else _MIN_DATE,
            reverse=True,
        )
        selected = []
        while len(selected) < limit:
            added = False
            for source_id in source_ids:
                if queues[source_id] and len(selected) < limit:
                    selected.append(queues[source_id].pop(0))
                    added = True
            if not added:
                break
        return selected

    def _resolved_ids(self, memberships):
        """Items that are done, one way or another: actively clustered, or
        permanently marked ineligible (excluded source, no extractable text,
        etc.) so they stop being recounted as "chưa xử lý" forever."""
        assigned = memberships.collection.distinct("source_item_id", {"active": True})
        ineligible = self.collection.database.cluster_jobs.distinct("source_item_id", {"status": "ineligible"})
        return assigned + ineligible

    def count_unclustered(self, memberships):
        return self.collection.count_documents({"_id": {"$nin": self._resolved_ids(memberships)}})
