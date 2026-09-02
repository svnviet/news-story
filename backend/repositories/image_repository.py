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

    def list_for_cluster(self, cluster_id):
        return list(
            self.collection.find({"cluster_id": cluster_id}).sort("position", 1)
        )
