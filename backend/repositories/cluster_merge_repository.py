from datetime import datetime, timezone

# A cluster with a document here has work built on its id: it may receive members, never move away.
_BUILT_ON = ("cluster_publications", "cluster_video_generations", "cluster_video_jobs")


class ClusterMergeRepository:
    """Reads the window a merge pass works on, and keeps what is needed to undo it."""

    def __init__(self, db):
        self.db = db
        self.runs = db.cluster_merge_runs

    def window(self, since) -> list[dict]:
        """Clusters that gained or published a story since `since`."""
        return list(self.db.story_clusters.find(
            {"status": {"$ne": "merged"}, "last_activity_at": {"$gte": since}},
            {"cluster_id": 1, "representative_item_id": 1, "article_count": 1,
             "folded_into_group_id": 1, "canonical_title": 1, "status": 1},
        ))

    def members(self, cluster_ids, batch=1000) -> dict:
        """{cluster_id: active members joined with their source item and snapshot}."""
        cluster_ids, rows = list(cluster_ids), []
        for i in range(0, len(cluster_ids), batch):
            rows += self.db.cluster_memberships.find(
                {"cluster_id": {"$in": cluster_ids[i:i + batch]}, "active": True},
                {"cluster_id": 1, "source_item_id": 1, "similarity_score": 1})
        items, snapshots = {}, {}
        ids = [row["source_item_id"] for row in rows]
        for i in range(0, len(ids), batch):
            items.update({d["_id"]: d for d in self.db.source_items.find({"_id": {"$in": ids[i:i + batch]}})})
        keys = [d.get("source_item_key") for d in items.values() if d.get("source_item_key")]
        for i in range(0, len(keys), batch):
            snapshots.update({d["source_item_id"]: d for d in self.db.source_snapshots.find(
                {"source_item_id": {"$in": keys[i:i + batch]}},
                {"source_item_id": 1, "text_content": 1, "extracted_blocks": 1})})
        found: dict = {}
        for row in rows:
            item = items.get(row["source_item_id"])
            if item and item.get("title_raw") and item.get("published_at"):
                member = {**item, "similarity_score": row.get("similarity_score", 0),
                          "snapshot": snapshots.get(item.get("source_item_key"))}
                found.setdefault(row["cluster_id"], []).append(member)
        return found

    def protected(self, cluster_ids) -> set:
        cluster_ids = list(cluster_ids)
        found = set()
        for name in _BUILT_ON:
            found |= set(self.db[name].distinct("cluster_id", {"cluster_id": {"$in": cluster_ids}}))
        return found

    def record(self, run_id, source_id, target_id, item_ids, source_status):
        """Written before the move, so a pass that dies half way can still be undone."""
        self.runs.insert_one({
            "run_id": run_id, "source_cluster_id": source_id, "target_cluster_id": target_id,
            "source_item_ids": item_ids, "source_status": source_status,
            "merged_at": datetime.now(timezone.utc), "undone_at": None,
        })

    def to_undo(self, run_id) -> list[dict]:
        return list(self.runs.find({"run_id": run_id, "undone_at": None}).sort("merged_at", -1))

    def undo_one(self, record):
        self.db.cluster_memberships.update_many(
            {"cluster_id": record["target_cluster_id"], "active": True,
             "source_item_id": {"$in": record["source_item_ids"]}},
            {"$set": {"cluster_id": record["source_cluster_id"]}})
        self.db.story_clusters.update_one(
            {"cluster_id": record["source_cluster_id"]},
            {"$set": {"status": record["source_status"]}, "$unset": {"merged_into": ""}})
        self.runs.update_one({"_id": record["_id"]}, {"$set": {"undone_at": datetime.now(timezone.utc)}})
