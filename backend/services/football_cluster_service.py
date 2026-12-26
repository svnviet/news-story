"""Read model for the football clusters page: pages and shapes what
news-nlp-sports (clients/sports_client.py) returns. No HTTP knowledge here --
that stays in the client."""

import logging
import math

logger = logging.getLogger(__name__)

PAGE_SIZE = 20
VIDEO_SCAN_PAGES = 5
VIDEO_SCAN_PAGE_SIZE = 200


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
        publications=None,
        schedules=None,
    ):
        self.publications = publications  # FootballVideoPublicationRepository
        self.schedules = schedules  # AutoPublishScheduleRepository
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

    def cluster_videos(self, cluster_id: str) -> dict:
        """The cluster's content items; each one whose video is finished gets
        a ``video`` (id, completed_at, file_path, and our YouTube
        ``publication`` state when we tracked an upload). Never fails because
        of the video lookup: the plan still shows, just without players."""
        data = self.sports.cluster_content_items(cluster_id)
        items = data.get("items", [])
        if items:
            videos = self._completed_videos_by_item()
            for item in items:
                video = videos.get(str(item.get("id")))
                if video:
                    item["video"] = self._video(video)
        return {"total": data.get("total", len(items)), "items": items}

    def _completed_videos_by_item(self) -> dict:
        """item_id -> its latest COMPLETED video. /videos has no per-cluster
        filter, so scan a bounded number of pages (newest first)."""
        by_item, offset = {}, 0
        try:
            for _ in range(VIDEO_SCAN_PAGES):
                data = self.sports.list_videos(limit=VIDEO_SCAN_PAGE_SIZE, offset=offset)
                page = data.get("items", [])
                for video in page:
                    by_item.setdefault(str(video.get("item_id")), video)
                offset += len(page)
                if not page or offset >= data.get("total", 0):
                    break
        except Exception:
            logger.warning("football: listing completed videos failed", exc_info=True)
        return by_item

    def _video(self, video: dict) -> dict:
        video_id = video["video_project_id"]
        row = self.publications.get(video_id) if self.publications else None
        return {
            "video_project_id": video_id,
            "completed_at": video.get("completed_at"),
            "file_path": f"/story-intelligence/football/videos/{video_id}/file",
            "schedule": {
                key: (video.get("schedule") or {}).get(key)
                for key in ("publish_at", "publish_expires_at", "state", "publish_status")
            },
            "publication": {
                "status": row.get("status"),
                "youtube_url": row.get("public_url"),
                "last_error": row.get("last_error"),
            }
            if row
            else None,
        }

    def list_all_videos(self, *, page: int = 1, status: str | None = None) -> dict:
        """Every finished video of the sports service with where it stands
        for YouTube: ``upload_status`` (uploaded / uploading / failed / due /
        scheduled / expired) and ``expected_upload_at`` (when it goes out, or
        went out). Newest first; ``status`` filters on ``upload_status``."""
        page = max(1, page)
        raw, offset, next_upload_at = [], 0, None
        while True:  # the service caps a page at 200
            data = self.sports.list_videos(limit=VIDEO_SCAN_PAGE_SIZE, offset=offset)
            batch = data.get("items", [])
            raw += batch
            offset += len(batch)
            next_upload_at = data.get("next_upload_at")
            if not batch or offset >= data.get("total", 0):
                break
        rows = [self._upload_row(video) for video in raw]
        counts: dict[str, int] = {}
        for row in rows:
            counts[row["upload_status"]] = counts.get(row["upload_status"], 0) + 1
        if status:
            rows = [row for row in rows if row["upload_status"] == status]
        rows.sort(key=lambda row: row.get("completed_at") or "", reverse=True)
        start = (page - 1) * self.page_size
        schedule = self.schedules.football_schedule() if self.schedules else None
        return {
            "videos": rows[start : start + self.page_size],
            "page": page,
            "total": len(rows),
            "total_pages": max(1, math.ceil(len(rows) / self.page_size)),
            "counts": counts,
            "next_upload_at": next_upload_at,
            # Without an enabled football schedule naming a channel nothing
            # is started, whatever the dates say.
            "upload_enabled": bool(schedule),
            "channel_id": (schedule or {}).get("channel_id"),
        }

    def _upload_row(self, video: dict) -> dict:
        video_id = video["video_project_id"]
        schedule = video.get("schedule") or {}
        match = video.get("match") or {}
        publication = self.publications.get(video_id) if self.publications else None
        publication_status = (publication or {}).get("status")
        sports_published = schedule.get("publish_status") == "PUBLISHED"
        publish_at = schedule.get("publish_at")
        if publication_status == "published" or (sports_published and not publication):
            upload_status = "uploaded"
        elif publication_status == "uploading" or publication_status == "reserved":
            upload_status = "uploading"
        elif publication_status == "failed":
            upload_status = "failed"
        elif schedule.get("state") == "EXPIRED":
            upload_status = "expired"
        elif schedule.get("state") == "DUE":
            upload_status = "due"
        else:
            upload_status = "scheduled"
        published_at = (publication or {}).get("published_at")
        return {
            "video_project_id": video_id,
            "cluster_id": video.get("cluster_id"),
            "content_type": video.get("content_type"),
            "title": (video.get("publish") or {}).get("title")
            or " vs ".join(
                name for name in (match.get("home_name"), match.get("away_name")) if name
            ),
            "match": f"{match.get('home_name', '')} - {match.get('away_name', '')}".strip(" -"),
            "kickoff_utc": match.get("kickoff_utc"),
            "completed_at": video.get("completed_at"),
            "upload_status": upload_status,
            "publish_at": publish_at,
            "publish_expires_at": schedule.get("publish_expires_at"),
            "expected_upload_at": published_at.isoformat() if hasattr(published_at, "isoformat") else (published_at or publish_at),
            "youtube_url": (publication or {}).get("public_url"),
            "last_error": (publication or {}).get("last_error"),
            "file_path": f"/story-intelligence/football/videos/{video_id}/file",
        }

    def content_item(self, item_id: str) -> dict:
        return self.sports.content_item(item_id)

    def open_video_file(self, video_project_id: str, range_header: str | None = None):
        """Streaming response of a finished MP4; the caller closes it."""
        return self.sports.stream_video_file(video_project_id, range_header=range_header)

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
