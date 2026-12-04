"""Read model for the football clusters page: pages and shapes what
news-nlp-sports (clients/sports_client.py) returns. No HTTP knowledge here --
that stays in the client."""

import math

PAGE_SIZE = 20


def team_name(team_id: str) -> str:
    """``team:man_utd`` -> ``Man Utd`` (the service sends ids only)."""
    return team_id.removeprefix("team:").replace("_", " ").title()


class FootballClusterNotFound(Exception):
    pass


class FootballClusterService:
    def __init__(
        self,
        sports_client,
        page_size: int = PAGE_SIZE,
        visible_teams: list[str] | None = None,
    ):
        self.sports = sports_client
        self.visible_teams = visible_teams or []
        self.page_size = page_size

    def list_clusters(
        self,
        *,
        page: int = 1,
        event_type: str | None = None,
        order: str = "recent",
        min_members: int = 2,
        team_id: str | None = None,
        role: str | None = None,
    ) -> dict:
        page = max(1, page)
        paging = {"limit": self.page_size, "offset": (page - 1) * self.page_size}
        if team_id:
            data = self.sports.team_clusters(
                team_id, event_type=event_type, role=role, order=order, **paging
            )
        else:
            data = self.sports.list_clusters(
                event_type=event_type, order=order, min_members=min_members, **paging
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
        team_id: str | None = None,
    ) -> dict:
        """Released stories (what may be published), paged."""
        page = max(1, page)
        data = self.sports.list_stories(
            validity=validity,
            handoff=handoff,
            team_id=team_id,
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

    def list_teams(self) -> dict:
        """Every team with its cluster counts per event type (one page: the
        service has ~130 teams)."""
        items, version, total = [], None, 0
        while True:  # the service caps a page at 200
            data = self.sports.list_teams(limit=200, offset=len(items))
            version = data.get("cluster_version")
            total = data.get("total", 0)
            page = data.get("items", [])
            items += page
            if not page or len(items) >= total:
                break
        data = {"cluster_version": version, "total": total, "items": items}
        teams = [
            {
                "team_id": item.get("team_id"),
                "name": team_name(item.get("team_id", "")),
                "cluster_count": item.get("cluster_count", 0),
                "by_event_type": item.get("by_event_type") or {},
                "last_published_at": item.get("last_published_at"),
            }
            for item in data.get("items", [])
            if not self.visible_teams or item.get("team_id") in self.visible_teams
        ]
        teams.sort(key=lambda t: t["name"].lower())
        return {
            "cluster_version": data.get("cluster_version"),
            "teams": teams,
            "total": len(teams),
        }

    def get_story(self, cluster_id: str) -> dict:
        """Story plan + its fact sheet + the evaluation behind the handoff."""
        return {
            "story": self.sports.get_story(cluster_id),
            "factsheet": self.sports.get_factsheet(cluster_id),
            "evaluation": self.sports.get_evaluation(cluster_id),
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
            "roles": item.get("roles") or [],
        }
