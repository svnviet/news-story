from datetime import datetime, timezone


class ClusterImageSelectionRepository:
    """A human editor's per-scene image picks from the "Tạo video chi tiết"
    manual review page (ImageMapping.tsx), persisted so they survive a page
    reload and can be fed back into the next StoryPlan build (see
    pipeline/video/story_plan.py) as a hint for vimo-ai's next generation --
    a best-effort nudge, not a guaranteed scene assignment, since vimo-ai
    only supports a round-robin "provided images" pool, not a true
    scene_id-keyed override (no such capability exists there yet)."""

    def __init__(self, db):
        self.collection = db.cluster_image_selections

    def ensure_indexes(self):
        self.collection.create_index("cluster_id", unique=True)

    def save(self, cluster_id, selections):
        """selections: ordered list of {"scene_id": str, "image_url": str}
        -- order matters, it's what gets handed to vimo-ai's round-robin
        provided-images pool (see build_story_plan's manual_image_urls)."""
        now = datetime.now(timezone.utc)
        self.collection.update_one(
            {"cluster_id": cluster_id},
            {
                "$set": {"selections": selections, "updated_at": now},
                "$setOnInsert": {"cluster_id": cluster_id, "created_at": now},
            },
            upsert=True,
        )
        return self.get(cluster_id)

    def get(self, cluster_id):
        return self.collection.find_one({"cluster_id": cluster_id})
