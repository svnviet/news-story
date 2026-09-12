class StoryStructurePreviewRepository:
    """Separate collection from `script_plans` on purpose -- see
    docs/scriptplan-generation-flow.html's rollout section. Nothing in the
    video-generation flow reads `story_structure_previews`; it exists only
    for the review page to show alongside the real ScriptPlan."""

    def __init__(self, db):
        self.collection = db.story_structure_previews

    def get_latest_for_cluster(self, cluster_id):
        return self.collection.find_one(
            {"cluster_id": cluster_id}, sort=[("generated_at", -1)]
        )

    def save(self, preview: dict):
        self.collection.update_one(
            {"cluster_id": preview["cluster_id"]},
            {"$set": preview},
            upsert=True,
        )
        return preview

    def ensure_indexes(self):
        self.collection.create_index("cluster_id", unique=True)
