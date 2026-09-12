from datetime import datetime, timezone


class ClusterImageCandidatesRepository:
    """Caches the per-scene "old vs. new candidate images" result computed by
    VideoPublishService.get_image_candidates for the "Tạo video chi tiết"
    manual review page (ImageMapping.tsx). Building that result calls
    vimo-ai's search-only image-search endpoint once per scene, so without
    a cache every reopen/reload of the review page re-runs (and re-costs)
    the same search. Keyed by (cluster_id, vimo_project_id): a retry/
    regenerate creates a new vimo_project_id, which naturally invalidates
    the old cache entry instead of serving stale candidates from a prior
    script generation."""

    def __init__(self, db):
        self.collection = db.cluster_image_candidates

    def ensure_indexes(self):
        self.collection.create_index("cluster_id", unique=True)

    def get(self, cluster_id, vimo_project_id):
        return self.collection.find_one(
            {"cluster_id": cluster_id, "vimo_project_id": vimo_project_id}
        )

    def save(self, cluster_id, vimo_project_id, scenes):
        now = datetime.now(timezone.utc)
        self.collection.update_one(
            {"cluster_id": cluster_id},
            {
                "$set": {
                    "vimo_project_id": vimo_project_id,
                    "scenes": scenes,
                    "updated_at": now,
                },
                "$setOnInsert": {"cluster_id": cluster_id, "created_at": now},
            },
            upsert=True,
        )

    def update_scenes(self, cluster_id, vimo_project_id, candidates_by_scene):
        """Merges freshly re-searched candidates for specific scenes (the
        "Tìm ảnh" button, search_images) into the cached document, so the
        next get_image_candidates call reflects them instead of the stale
        ones from the original search. No-ops if nothing is cached yet for
        this project -- get_image_candidates always runs before search_images
        in the UI flow, so that should never actually happen."""
        doc = self.get(cluster_id, vimo_project_id)
        if not doc:
            return
        scenes = doc.get("scenes", [])
        for scene in scenes:
            if scene["scene_id"] in candidates_by_scene:
                scene["candidates"] = candidates_by_scene[scene["scene_id"]]
        self.collection.update_one(
            {"cluster_id": cluster_id, "vimo_project_id": vimo_project_id},
            {"$set": {"scenes": scenes, "updated_at": datetime.now(timezone.utc)}},
        )
