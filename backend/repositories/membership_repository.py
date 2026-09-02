from datetime import datetime, timezone

from .source_item_repository import mongo_id


class MembershipRepository:
    def __init__(self, db):
        self.collection, self.items = db.cluster_memberships, db.source_items

    def get_active_for_item(self, item_id):
        return self.collection.find_one(
            {"source_item_id": mongo_id(item_id), "active": True}
        )

    def add(self, document):
        self.collection.update_one(
            {"source_item_id": document["source_item_id"], "active": True},
            {"$setOnInsert": document},
            upsert=True,
        )
        return self.get_active_for_item(document["source_item_id"])

    def list_for_cluster(self, cluster_id, include_items=False):
        members = list(self.collection.find({"cluster_id": cluster_id, "active": True}))
        if include_items:
            item_map = {
                i["_id"]: i
                for i in self.items.find(
                    {"_id": {"$in": [m["source_item_id"] for m in members]}}
                )
            }
            for member in members:
                # Preserve the membership document identity before the source
                # item projection replaces `_id`. Callers need both identities
                # for audit/removal operations.
                member["membership_id"] = member["_id"]
                member.update(item_map.get(member["source_item_id"], {}))
        return members

    def move(self, item_id, target):
        now = datetime.now(timezone.utc)
        item_id = mongo_id(item_id)
        old = self.get_active_for_item(item_id)
        if old and old["cluster_id"] == target:
            return old
        if old:
            self.collection.update_one(
                {"_id": old["_id"]}, {"$set": {"active": False, "removed_at": now}}
            )
        return self.add(
            {
                "cluster_id": target,
                "source_item_id": item_id,
                "source_id": old.get("source_id") if old else "unknown",
                "similarity_score": 1.0,
                "assignment_method": "manual-move-v3",
                "assignment_status": "manual",
                "active": True,
                "assigned_at": now,
                "removed_at": None,
            }
        )

    def remove(self, item_id, reason="manual-removed"):
        now = datetime.now(timezone.utc)
        old = self.get_active_for_item(mongo_id(item_id))
        if not old:
            return None
        self.collection.update_one(
            {"_id": old["_id"]},
            {"$set": {"active": False, "removed_at": now, "removal_reason": reason}},
        )
        return old

    def merge(self, source, target):
        return self.collection.update_many(
            {"cluster_id": source, "active": True},
            {"$set": {"cluster_id": target}},
        ).modified_count

    def ensure_indexes(self):
        self.collection.create_index(
            [("source_item_id", 1)],
            unique=True,
            partialFilterExpression={"active": True},
        )
        self.collection.create_index(
            [("cluster_id", 1), ("active", 1), ("assigned_at", -1)]
        )
