from datetime import datetime, timezone

from pymongo import ReturnDocument

# Slots claim a cluster the moment generation starts, so the same cluster
# is never picked twice while its video is in flight or already uploading.
ACTIVE_STATUSES = ("generating", "selecting", "ready", "uploading")


class AutoPublishSlotRepository:
    """One row per (category, VN calendar date, HH:MM slot) -- the
    autonomous publisher's durable memory of which cluster it picked for
    which scheduled upload, so a restart doesn't re-pick or double-publish."""

    def __init__(self, db):
        self.collection = db.auto_publish_slots

    def ensure_indexes(self):
        self.collection.create_index([("category_id", 1), ("date", 1), ("slot_time", 1)], unique=True)
        self.collection.create_index("status")
        self.collection.create_index("cluster_id")

    def ensure_slot(self, category_id, date, slot_time):
        now = datetime.now(timezone.utc)
        self.collection.update_one(
            {"category_id": category_id, "date": date, "slot_time": slot_time},
            {
                "$setOnInsert": {
                    "category_id": category_id,
                    "date": date,
                    "slot_time": slot_time,
                    "status": "pending_selection",
                    "cluster_id": None,
                    "tried_cluster_ids": [],
                    "created_at": now,
                    "updated_at": now,
                }
            },
            upsert=True,
        )
        return self.collection.find_one({"category_id": category_id, "date": date, "slot_time": slot_time})

    def update(self, slot_id, changes):
        self.collection.update_one({"_id": slot_id}, {"$set": {**changes, "updated_at": datetime.now(timezone.utc)}})

    def claim(self, slot_id, *, from_status, to_status):
        """Atomically transitions a slot's status -- the only safe way to
        move a slot off a shared starting status (pending_selection, ready)
        when up to AUTO_PUBLISH_CONCURRENCY categories are being advanced
        in parallel, or an overlapping tick starts before the previous one
        finished. Returns the updated doc if this call won the race, None
        if another worker already claimed it first -- callers must treat
        None as "someone else is handling this, do nothing"."""
        return self.collection.find_one_and_update(
            {"_id": slot_id, "status": from_status},
            {"$set": {"status": to_status, "updated_at": datetime.now(timezone.utc)}},
            return_document=ReturnDocument.AFTER,
        )

    def add_tried_cluster(self, slot_id, cluster_id):
        """Records a cluster that was selected for this slot but turned out
        not to be usable (e.g. no fact sheet yet), so the next tick tries a
        different candidate instead of picking the same one again."""
        self.collection.update_one(
            {"_id": slot_id},
            {"$addToSet": {"tried_cluster_ids": cluster_id}, "$set": {"updated_at": datetime.now(timezone.utc)}},
        )

    def active_cluster_ids(self):
        """Clusters already claimed by a slot that hasn't reached a
        terminal state -- never pick the same cluster into a second slot."""
        return set(self.collection.distinct("cluster_id", {"status": {"$in": ACTIVE_STATUSES}, "cluster_id": {"$ne": None}}))

    def list_by_status(self, status):
        return list(self.collection.find({"status": status}))

    def count_published_today(self, category_id, date):
        return self.collection.count_documents({"category_id": category_id, "date": date, "status": "published"})
