class ClusterGroupRepository:
    """One row per proposed/approved same-event grouping of clusters.

    Downstream of this: pipeline/grouping/group_materializer.py turns an
    approved group into a synthetic cluster + merged fact sheet (via
    ClusterRepository/FactSheetRepository), which the rest of the video
    pipeline (ScriptPlanner, build_story_plan, VideoPublishService) then
    consumes exactly like any other cluster -- unmodified."""

    def __init__(self, db):
        self.collection = db.cluster_groups

    def get(self, group_id):
        return self.collection.find_one({"group_id": group_id})

    def create(self, document):
        self.collection.insert_one(document)
        return document

    def update(self, group_id, changes):
        self.collection.update_one({"group_id": group_id}, {"$set": changes})
        return self.get(group_id)

    def list(self, status=None, limit=50):
        query = {"status": status} if status else {}
        return list(self.collection.find(query).sort("created_at", -1).limit(limit))

    def find_active_for_cluster(self, cluster_id):
        """An existing non-rejected group this cluster already belongs to,
        if any -- a seed/candidate already spoken for should not be
        proposed into a second, overlapping group."""
        return self.collection.find_one(
            {
                "member_cluster_ids": cluster_id,
                "status": {"$in": ["proposed", "approved", "materialized"]},
            }
        )

    def ensure_indexes(self):
        self.collection.create_index("group_id", unique=True)
        self.collection.create_index("status")
        self.collection.create_index("member_cluster_ids")
