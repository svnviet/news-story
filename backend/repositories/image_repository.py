class ClusterImageRepository:
    """Per-event (cluster) image catalog - reusable assets for later video
    generation, kept separate from the raw crawl (`source_snapshots.
    extracted_blocks`) so usage-rights review and curation don't touch
    crawl evidence."""

    def __init__(self, db):
        self.collection = db.cluster_images

    def ensure_indexes(self):
        self.collection.create_index(
            [("cluster_id", 1), ("content_hash", 1)], unique=True
        )
        self.collection.create_index(
            [("cluster_id", 1), ("usage_status", 1), ("position", 1)]
        )

    def upsert(self, document, now):
        self.collection.update_one(
            {
                "cluster_id": document["cluster_id"],
                "content_hash": document["content_hash"],
            },
            {"$set": document, "$setOnInsert": {"created_at": now}},
            upsert=True,
        )

    def delete_by_hash(self, cluster_id, content_hash) -> int:
        """Detach one image from the cluster (it can no longer be shown)."""
        return self.collection.delete_one(
            {"cluster_id": cluster_id, "content_hash": content_hash}
        ).deleted_count

    def list_for_cluster(self, cluster_id):
        return list(
            self.collection.find({"cluster_id": cluster_id}).sort("position", 1)
        )

    def list_for_cluster_many(self, cluster_ids):
        """Same as list_for_cluster, but unioned across several cluster_ids
        -- used for a materialized group's synthetic cluster, whose own
        member clusters' rows (see resolve_image_cluster_ids) are what
        actually need showing."""
        return list(
            self.collection.find({"cluster_id": {"$in": cluster_ids}}).sort(
                "position", 1
            )
        )

    @staticmethod
    def resolve_image_cluster_ids(cluster, cluster_id):
        """Which cluster_id(s) this collection's rows actually live under
        for `cluster_id`. GroupMaterializer (pipeline/grouping/
        group_materializer.py) unions entities/keywords/candidate_tokens/
        source_ids etc. onto a materialized group's new synthetic
        cluster_id, but never re-keys (or copies) its member clusters' own
        cluster_images rows onto it -- those rows were written at original
        clustering time, under each member's own (still-valid) cluster_id.
        Without this, list_for_cluster(group_cluster_id) always returns
        empty for a materialized group, even though the member clusters'
        images still exist. Falls back to [cluster_id] for a plain
        cluster, or when `cluster` is missing/not a group."""
        if cluster and cluster.get("is_group") and cluster.get("member_cluster_ids"):
            return cluster["member_cluster_ids"]
        return [cluster_id]
