"""Read model for the football clusters page: pages and shapes what
news-nlp-sports (clients/sports_client.py) returns. No HTTP knowledge here --
that stays in the client."""

import math

PAGE_SIZE = 20


class FootballClusterNotFound(Exception):
    pass


class FootballClusterService:
    def __init__(self, sports_client, page_size: int = PAGE_SIZE):
        self.sports = sports_client
        self.page_size = page_size

    def list_clusters(
        self,
        *,
        page: int = 1,
        event_type: str | None = None,
        order: str = "recent",
        min_members: int = 2,
    ) -> dict:
        page = max(1, page)
        data = self.sports.list_clusters(
            event_type=event_type,
            order=order,
            min_members=min_members,
            limit=self.page_size,
            offset=(page - 1) * self.page_size,
        )
        total = data.get("total", 0)
        return {
            "cluster_version": data.get("cluster_version"),
            "clusters": [self._row(item) for item in data.get("items", [])],
            "page": page,
            "total": total,
            "total_pages": max(1, math.ceil(total / self.page_size)),
        }

    def list_stories(
        self,
        *,
        page: int = 1,
        validity: str | None = None,
        handoff: str | None = None,
    ) -> dict:
        """Released stories (what may be published), paged."""
        page = max(1, page)
        data = self.sports.list_stories(
            validity=validity,
            handoff=handoff,
            limit=self.page_size,
            offset=(page - 1) * self.page_size,
        )
        total = data.get("total", 0)
        return {
            "cluster_version": data.get("cluster_version"),
            "stories": data.get("items", []),
            "page": page,
            "total": total,
            "total_pages": max(1, math.ceil(total / self.page_size)),
        }

    def get_cluster(self, cluster_id: str) -> dict:
        return self.sports.get_cluster(cluster_id)

    @staticmethod
    def _row(item: dict) -> dict:
        key = item.get("key") or {}
        return {
            "cluster_id": item.get("cluster_id"),
            "event_type": item.get("event_type"),
            "title": item.get("title"),
            "teams": [t.removeprefix("team:") for t in (key.get("teams") or "").split(",") if t],
            "event_date": key.get("event_date"),
            "key": key,
            "member_count": item.get("member_count", 0),
            "first_published_at": item.get("first_published_at"),
            "last_published_at": item.get("last_published_at"),
            "handoff": item.get("handoff"),
        }
