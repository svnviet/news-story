import re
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

    def get_by_canonical_url(self, canonical_url):
        return self.collection.find_one({"canonical_url": canonical_url})

    def add_trend_keyword(self, item_id, keyword):
        """Keep the audited trend signal and public/search keywords in sync."""
        keyword = (keyword or "").strip()
        if not keyword:
            return self.get(item_id)
        self.collection.update_one(
            {"_id": mongo_id(item_id)},
            {
                "$addToSet": {
                    "keywords": keyword,
                    "trend_keywords": keyword,
                }
            },
        )
        return self.get(item_id)

    def list_unclustered(self, memberships, limit=100):
        """Select recent unclustered items fairly across publishers.

        A single global date sort lets a large/fresher publisher monopolize
        every batch and can permanently starve sources with an older backlog.
        Each round therefore takes at most one item per source.
        """
        limit = max(1, limit)
        assigned = self._resolved_ids(memberships)
        source_ids = sorted(
            value for value in self.collection.distinct("source_id") if value
        )
        queues = {
            source_id: list(
                self.collection.find(
                    {"source_id": source_id, "_id": {"$nin": assigned}}
                )
                .sort("published_at", -1)
                .limit(limit)
            )
            for source_id in source_ids
        }
        # Start with the source whose next item is freshest, then round-robin.
        source_ids.sort(
            key=lambda source_id: (
                queues[source_id][0].get("published_at")
                if queues[source_id]
                else _MIN_DATE
            ),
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
        ineligible = self.collection.database.cluster_jobs.distinct(
            "source_item_id", {"status": "ineligible"}
        )
        return assigned + ineligible

    def count_unclustered(self, memberships, extra_query=None):
        query = {"_id": {"$nin": self._resolved_ids(memberships)}}
        if extra_query:
            query.update(extra_query)
        return self.collection.count_documents(query)

    def search(self, memberships, text, exclude_cluster_id=None, limit=20):
        """Title search for the "add news to cluster" picker. Annotates each
        hit with its current active cluster_id (if any) so the UI can warn
        before re-moving an item that's already elsewhere, instead of moving
        it blind."""
        limit = max(1, min(limit, 50))
        query = (
            {"title_raw": {"$regex": re.escape(text), "$options": "i"}} if text else {}
        )
        items = list(
            self.collection.find(query).sort("published_at", -1).limit(limit * 3)
        )
        active_by_item = {
            m["source_item_id"]: m["cluster_id"]
            for m in memberships.collection.find(
                {"active": True}, {"source_item_id": 1, "cluster_id": 1}
            )
        }
        results = []
        for item in items:
            current_cluster_id = active_by_item.get(item["_id"])
            if exclude_cluster_id and current_cluster_id == exclude_cluster_id:
                continue
            item["current_cluster_id"] = current_cluster_id
            results.append(item)
            if len(results) >= limit:
                break
        return results
