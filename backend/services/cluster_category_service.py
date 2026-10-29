"""Cluster categories ("Chính sách", ...): editorial menus a cluster is
assigned to by hand, many-to-many and independent of story_clusters.
category_id. See repositories/cluster_category_repository.py."""

from repositories.cluster_category_repository import (
    ClusterCategoryMapRepository,
    ClusterCategoryRepository,
)
from repositories.cluster_repository import ClusterRepository

PAGE_SIZE = 20


class ClusterCategoryNotFound(Exception):
    pass


class ClusterNotFound(Exception):
    pass


class ClusterCategoryService:
    def __init__(self, db):
        self.categories = ClusterCategoryRepository(db)
        self.mappings = ClusterCategoryMapRepository(db)
        self.clusters = ClusterRepository(db)

    def list_categories(self):
        counts = self.mappings.count_by_category()
        return [
            {
                "category_id": category["category_id"],
                "name": category["name"],
                "cluster_count": counts.get(category["category_id"], 0),
            }
            for category in self.categories.list()
        ]

    def _require_category(self, category_id):
        category = self.categories.get(category_id)
        if not category:
            raise ClusterCategoryNotFound(category_id)
        return category

    def list_clusters(self, category_id, page=1):
        category = self._require_category(category_id)
        total = self.mappings.count(category_id)
        total_pages = max(1, -(-total // PAGE_SIZE))
        page = min(max(1, page), total_pages)
        rows = self.mappings.page(category_id, (page - 1) * PAGE_SIZE, PAGE_SIZE)
        clusters = {
            cluster["cluster_id"]: cluster
            for cluster in self.clusters.list(
                {"cluster_id": {"$in": [row["cluster_id"] for row in rows]}},
                limit=PAGE_SIZE,
            )
        }
        items = []
        for row in rows:
            cluster = clusters.get(row["cluster_id"])
            if not cluster:
                continue
            items.append(
                {
                    "cluster_id": cluster["cluster_id"],
                    "canonical_title": cluster.get("canonical_title"),
                    "status": cluster.get("status"),
                    "category_id": cluster.get("category_id"),
                    "article_count": cluster.get("article_count", 0),
                    "source_count": cluster.get("source_count", 0),
                    "trend": cluster.get("trend") or {},
                    "last_activity_at": cluster.get("last_activity_at"),
                    "assigned_at": row.get("assigned_at"),
                }
            )
        return {
            "category": {"category_id": category["category_id"], "name": category["name"]},
            "clusters": items,
            "page": page,
            "total_pages": total_pages,
            "total": total,
        }

    def assign(self, cluster_id, category_id, assigned_by=None):
        self._require_category(category_id)
        if not self.clusters.get(cluster_id):
            raise ClusterNotFound(cluster_id)
        self.mappings.assign(cluster_id, category_id, assigned_by)
        return {"cluster_id": cluster_id, "category_id": category_id, "assigned": True}

    def remove(self, cluster_id, category_id):
        self._require_category(category_id)
        removed = self.mappings.remove(cluster_id, category_id)
        return {"cluster_id": cluster_id, "category_id": category_id, "removed": bool(removed)}

    def category_ids_by_cluster(self, cluster_ids):
        return self.mappings.category_ids_by_cluster(cluster_ids)
