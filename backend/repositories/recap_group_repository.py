import uuid
from datetime import datetime, timezone

from pymongo import ReturnDocument


class RecapGroupRepository:
    """Ordered groups of clusters whose published videos are stitched into one
    recap video BY VIMO-AI (docs/vimo-recap-composition-api-spec.md). Kept apart
    from cluster_groups on purpose: those are matcher proposals with an
    approve/materialize lifecycle that a recap group must never trigger, and the
    GroupProposalWorker must never touch it. Nothing here calls another service."""

    def __init__(self, db):
        self.collection = db.recap_groups

    def ensure_indexes(self):
        self.collection.create_index("group_id", unique=True)
        self.collection.create_index([("status", 1), ("updated_at", -1)])
        # One automatic group per ISO week; manual groups have week = None.
        self.collection.create_index(
            "week", unique=True, partialFilterExpression={"week": {"$type": "string"}}
        )

    @staticmethod
    def _now():
        return datetime.now(timezone.utc)

    @staticmethod
    def new_id():
        """Chosen before the group exists so the OBS workflow run (whose id is
        the group id) can start with the select step and still be reported
        when selection fails."""
        return f"rcp_{uuid.uuid4().hex[:16]}"

    def create(self, document):
        now = self._now()
        group = {
            "group_id": self.new_id(),
            "group_type": "weekly_recap",
            "status": "draft",
            "revision": 1,
            "chapters": [],
            "items": [],
            "week": None,
            "vimo": {
                "composition_id": None,
                "status": None,
                "sent_at": None,
                "completed_at": None,
                "failure": None,
            },
            **document,
            "created_at": now,
            "updated_at": now,
        }
        self.collection.insert_one(group)
        return group

    def get(self, group_id):
        return self.collection.find_one({"group_id": group_id})

    def get_by_week(self, week):
        return self.collection.find_one({"week": week, "status": {"$ne": "merged"}})

    def list(self, status=None, week=None, limit=50):
        query = {}
        if status:
            query["status"] = status
        if week:
            query["week"] = week
        return list(self.collection.find(query).sort("created_at", -1).limit(limit))

    IN_FLIGHT = ("sent", "rendering")

    def list_in_flight(self):
        """Groups handed to vimo-ai and not yet finished: what the background
        poll and a webhook have to keep an eye on."""
        return list(self.collection.find({"status": {"$in": list(self.IN_FLIGHT)}}))

    def count_in_flight(self):
        return self.collection.count_documents({"status": {"$in": list(self.IN_FLIGHT)}})

    def find_by_composition(self, composition_id):
        return self.collection.find_one({"vimo.composition_id": composition_id})

    def update(self, group_id, changes, expected_revision=None):
        """Bumps revision. With expected_revision a concurrent edit makes this
        return None instead of overwriting it."""
        query = {"group_id": group_id}
        if expected_revision is not None:
            query["revision"] = expected_revision
        return self.collection.find_one_and_update(
            query,
            {"$set": {**changes, "updated_at": self._now()}, "$inc": {"revision": 1}},
            return_document=ReturnDocument.AFTER,
        )
