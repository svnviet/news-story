from datetime import datetime, timezone


class ClusterTemplateFactSelectionRepository:
    """A human editor's per-template fact selection from "Tạo story chi
    tiết" (FactSelection.tsx) -- persisted independently of an actual
    story submission (previewStoryPlan/build_preview) so switching
    templates back and forth doesn't lose a manual pick, and reopening
    the page for a given template restores exactly what was chosen for
    it, not just whatever the last *submitted* story happened to use.

    Keyed on (cluster_id, template_id), not cluster_id alone, since
    different templates have different section/duration limits and so
    legitimately warrant different fact picks for the same cluster."""

    def __init__(self, db):
        self.collection = db.cluster_template_fact_selections

    def ensure_indexes(self):
        self.collection.create_index(
            [("cluster_id", 1), ("template_id", 1)], unique=True
        )

    def save(self, cluster_id, template_id, fact_ids):
        now = datetime.now(timezone.utc)
        self.collection.update_one(
            {"cluster_id": cluster_id, "template_id": template_id},
            {
                "$set": {"fact_ids": fact_ids, "updated_at": now},
                "$setOnInsert": {
                    "cluster_id": cluster_id,
                    "template_id": template_id,
                    "created_at": now,
                },
            },
            upsert=True,
        )
        return self.get(cluster_id, template_id)

    def get(self, cluster_id, template_id):
        return self.collection.find_one(
            {"cluster_id": cluster_id, "template_id": template_id}
        )
