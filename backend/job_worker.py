"""Shared durable MongoDB job claiming primitives."""

from datetime import datetime, timedelta, timezone

from pymongo import ReturnDocument

SCHEDULE_PRIORITY = 0
PIPELINE_PRIORITY = 50
MANUAL_PRIORITY = 100


class MongoJobWorker:
    def __init__(self, collection, max_attempts=3, lease_minutes=15):
        self.jobs = collection
        self.max_attempts = max_attempts
        self.lease_minutes = lease_minutes

    def claim(self, extra_filter=None):
        now = datetime.now(timezone.utc)
        stale = now - timedelta(minutes=self.lease_minutes)
        query = {
            "attempts": {"$lt": self.max_attempts},
            "$or": [
                {"status": {"$in": ["pending", "failed"]}},
                {"status": "processing", "started_at": {"$lt": stale}},
            ],
        }
        if extra_filter:
            query = {"$and": [query, extra_filter]}
        return self.jobs.find_one_and_update(
            query,
            {
                "$set": {"status": "processing", "started_at": now, "updated_at": now},
                "$inc": {"attempts": 1},
            },
            sort=[("priority", -1), ("queued_at", 1)],
            return_document=ReturnDocument.AFTER,
        )

    def finish(self, job, status, result=None, error=None):
        now = datetime.now(timezone.utc)
        self.jobs.update_one(
            {"_id": job["_id"]},
            {
                "$set": {
                    "status": status,
                    "result": result,
                    "last_error": error,
                    "finished_at": now,
                    "updated_at": now,
                }
            },
        )


def enqueue_latest(collection, identity, payload):
    """Create or reset a latest-state job without producing duplicates."""
    now = datetime.now(timezone.utc)
    collection.update_one(
        identity,
        {
            "$set": {
                **identity,
                **payload,
                "priority": payload.get("priority", SCHEDULE_PRIORITY),
                "status": "pending",
                "attempts": 0,
                "queued_at": now,
                "updated_at": now,
                "last_error": None,
            }
        },
        upsert=True,
    )
