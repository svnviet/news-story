"""Cluster categories ("Chính sách", ...): editorial menus a cluster is
assigned to by hand, many-to-many and independent of story_clusters.
category_id. See repositories/cluster_category_repository.py."""

from repositories.cluster_category_repository import (
    ClusterCategoryMapRepository,
    ClusterCategoryRepository,
)
from repositories.cluster_repository import ClusterRepository

PAGE_SIZE = 20

# Who put a cluster in a category tells where it comes from. "gov" clusters are
# rooted in a government document (origin == "gov") and carry their related
# news clusters as members; single RSS clusters and per-document news groups
# are no longer filed in a category.
PACKAGES = {
    "gov": ("gov-cluster",),  # one cluster per government document, news attached
    "football": ("football-cluster",),  # global football press (foreign language), see docs/global-football-clusters-spec.md
}
PACKAGE_LABELS = {
    "gov": "Văn bản gov",
    "football": "Bóng đá toàn cầu",
}
MAX_RELATED = 8


def package_of(assigned_by):
    for package, assigners in PACKAGES.items():
        if assigned_by in assigners:
            return package
    return "other"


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

    def _package_filter(self, package):
        if package in PACKAGES:
            return {"assigned_by": PACKAGES[package]}
        return {}

    def package_counts(self, category_id):
        counts = {package: 0 for package in PACKAGE_LABELS}
        for assigner, count in self.mappings.counts_by_assigner(category_id).items():
            package = package_of(assigner)
            counts[package] = counts.get(package, 0) + count
        return counts

    def list_clusters(self, category_id, page=1, package=None):
        category = self._require_category(category_id)
        scope = self._package_filter(package)
        total = self.mappings.count(category_id, **scope)
        total_pages = max(1, -(-total // PAGE_SIZE))
        page = min(max(1, page), total_pages)
        rows = self.mappings.page(category_id, (page - 1) * PAGE_SIZE, PAGE_SIZE, **scope)
        clusters = {
            cluster["cluster_id"]: cluster
            for cluster in self.clusters.list(
                {"cluster_id": {"$in": [row["cluster_id"] for row in rows]}},
                limit=PAGE_SIZE,
            )
        }
        related = self._related_by_cluster(clusters.values())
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
                    "package": package_of(row.get("assigned_by")),
                    "gov_document_numbers": cluster.get("gov_document_numbers") or [],
                    "member_count": len(cluster.get("member_cluster_ids") or []),
                    "related": related.get(cluster["cluster_id"], []),
                    "video_ready": cluster.get("video_ready"),
                    "video_blocker": cluster.get("video_blocker"),
                }
            )
        return {
            "category": {"category_id": category["category_id"], "name": category["name"]},
            "clusters": items,
            "page": page,
            "total_pages": total_pages,
            "total": total,
            "packages": self.package_counts(category_id),
        }

    def _related_by_cluster(self, parents):
        """cluster_id -> its related news clusters (the members of a gov
        cluster), biggest coverage first. One query for the whole page."""
        member_ids = {
            member_id
            for parent in parents
            for member_id in (parent.get("member_cluster_ids") or [])
        }
        if not member_ids:
            return {}
        members = {
            member["cluster_id"]: member
            for member in self.clusters.list({"cluster_id": {"$in": list(member_ids)}}, limit=len(member_ids))
        }
        related = {}
        for parent in parents:
            rows = [members[m] for m in (parent.get("member_cluster_ids") or []) if m in members]
            rows.sort(key=lambda m: m.get("article_count", 0), reverse=True)
            related[parent["cluster_id"]] = [
                {
                    "cluster_id": m["cluster_id"],
                    "canonical_title": m.get("canonical_title"),
                    "article_count": m.get("article_count", 0),
                    "source_count": m.get("source_count", 0),
                    "last_activity_at": m.get("last_activity_at"),
                }
                for m in rows[:MAX_RELATED]
            ]
        return related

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
