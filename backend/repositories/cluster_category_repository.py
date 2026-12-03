from datetime import datetime, timezone

# Editorial groupings of clusters (menus like "Chính sách"), deliberately
# separate from story_clusters.category_id (the topical category the
# pipeline assigns): a cluster can sit in several of these at once and
# assigning one never touches category_id. "chinh-sach" is the first, "football" (the sports cluster, fed by the football pipeline) the second.
DEFAULT_CLUSTER_CATEGORIES = (
    {"category_id": "chinh-sach", "name": "Chính sách", "position": 1},
    {"category_id": "football", "name": "Bóng đá", "position": 2},
)


class ClusterCategoryRepository:
    """The cluster-category catalogue itself: one row per menu."""

    def __init__(self, db):
        self.collection = db.cluster_categories

    def get(self, category_id):
        return self.collection.find_one({"category_id": category_id})

    def list(self):
        return list(self.collection.find({}).sort("position", 1))

    def ensure_indexes(self):
        self.collection.create_index("category_id", unique=True)
        for default in DEFAULT_CLUSTER_CATEGORIES:
            self.collection.update_one(
                {"category_id": default["category_id"]},
                {
                    "$setOnInsert": {
                        **default,
                        "created_at": datetime.now(timezone.utc),
                    }
                },
                upsert=True,
            )


class ClusterCategoryMapRepository:
    """Many-to-many map: one row per (cluster, cluster-category) pair, so a
    cluster can belong to several categories independently of each other and
    of story_clusters.category_id."""

    def __init__(self, db):
        self.collection = db.cluster_category_map

    def assign(self, cluster_id, category_id, assigned_by=None, meta=None):
        """Idempotent: assigning a pair that already exists keeps the
        original assigned_at/assigned_by."""
        self.collection.update_one(
            {"cluster_id": cluster_id, "category_id": category_id},
            {
                "$setOnInsert": {
                    "cluster_id": cluster_id,
                    "category_id": category_id,
                    "assigned_at": datetime.now(timezone.utc),
                    "assigned_by": assigned_by,
                    **({"meta": meta} if meta else {}),
                }
            },
            upsert=True,
        )

    def remove(self, cluster_id, category_id):
        return self.collection.delete_one(
            {"cluster_id": cluster_id, "category_id": category_id}
        ).deleted_count

    def count_by_category(self):
        rows = self.collection.aggregate(
            [{"$group": {"_id": "$category_id", "count": {"$sum": 1}}}]
        )
        return {row["_id"]: row["count"] for row in rows}

    @staticmethod
    def _query(category_id, assigned_by=None, other_than=None):
        """assigned_by: only rows assigned by one of these; other_than: only
        rows assigned by none of these (a missing assigned_by counts as such)."""
        query = {"category_id": category_id}
        if assigned_by:
            query["assigned_by"] = {"$in": list(assigned_by)}
        elif other_than:
            query["assigned_by"] = {"$nin": list(other_than)}
        return query

    def count(self, category_id, assigned_by=None, other_than=None):
        return self.collection.count_documents(self._query(category_id, assigned_by, other_than))

    def page(self, category_id, skip, limit, assigned_by=None, other_than=None):
        return list(
            self.collection.find(self._query(category_id, assigned_by, other_than))
            .sort("assigned_at", -1)
            .skip(skip)
            .limit(limit)
        )

    def counts_by_assigner(self, category_id):
        rows = self.collection.aggregate(
            [{"$match": {"category_id": category_id}}, {"$group": {"_id": "$assigned_by", "count": {"$sum": 1}}}]
        )
        return {row["_id"]: row["count"] for row in rows}

    def category_ids_by_cluster(self, cluster_ids):
        mapping = {}
        for row in self.collection.find(
            {"cluster_id": {"$in": list(cluster_ids)}},
            {"cluster_id": 1, "category_id": 1},
        ):
            mapping.setdefault(row["cluster_id"], []).append(row["category_id"])
        return mapping

    def ensure_indexes(self):
        self.collection.create_index(
            [("cluster_id", 1), ("category_id", 1)], unique=True
        )
        self.collection.create_index([("category_id", 1), ("assigned_at", -1)])
