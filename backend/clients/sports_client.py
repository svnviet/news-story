"""Client for news-nlp-sports (https://football.vimob.sbs): football event
clusters, story plans, fact sheets and releases.

Auth is an ``X-API-Key`` header on every route except ``/health``.
``/stories`` and ``/releases`` serve only released versions (safe to publish
from); ``/clusters`` and ``/pipeline`` serve the latest data, released or not,
so they are for inspection and operations, never for publishing.

Contract notes callers must respect (docs/api-stories.md of that service):
  * publish only stories with ``validity == "valid"`` and re-read right before
    publishing -- the plan changes when new articles arrive;
  * always surface ``caveats`` / ``unresolved_questions``;
  * ``cluster_id`` changes when the Phase 3 version changes, so persist the
    cluster ``key`` (teams + event_date) next to it, not the id alone.
"""

from .http_service_client import HttpServiceClient

Validity = str  # "valid" | "expired" | "unknown"
Handoff = str  # "send" | "send_with_caveats" | "reject"


class SportsClient:
    def __init__(
        self,
        base_url: str,
        api_key: str = "",
        *,
        http: HttpServiceClient | None = None,
        timeout_seconds: float = 30,
    ):
        headers = {"X-API-Key": api_key} if api_key else None
        self.http = http or HttpServiceClient(
            base_url, timeout_seconds=timeout_seconds, headers=headers
        )

    # -- stories (released versions only) ----------------------------------

    def list_stories(
        self,
        *,
        validity: Validity | None = None,
        handoff: Handoff | None = None,
        team_id: str | None = None,
        limit: int = 50,
        offset: int = 0,
    ) -> dict:
        """Released story list: ``processor_version``, ``cluster_version``,
        ``total``, ``limit``, ``offset``, ``items`` (cluster_id, event_type,
        summary, handoff, validity, valid_until, created_at, caveats)."""
        return self.http.request_json(
            "GET",
            "/stories",
            params=_clean(
                validity=validity,
                handoff=handoff,
                team_id=team_id,
                limit=limit,
                offset=offset,
            ),
        )

    def get_story(self, cluster_id: str) -> dict:
        """Story plan: handoff, validity, title_candidates, central_story,
        key_facts, supporting_facts, caveats, unresolved_questions, ..."""
        return self.http.request_json("GET", f"/stories/{cluster_id}")

    def get_factsheet(self, cluster_id: str) -> dict:
        """``facts`` (look up key_facts' fact_id here), ``unresolved_facts``,
        ``rejected_claims``."""
        return self.http.request_json("GET", f"/stories/{cluster_id}/factsheet")

    def get_timeline(self, cluster_id: str) -> dict:
        return self.http.request_json("GET", f"/stories/{cluster_id}/timeline")

    def get_evaluation(self, cluster_id: str) -> dict:
        """The reasons behind the story's ``handoff``."""
        return self.http.request_json("GET", f"/stories/{cluster_id}/evaluation")

    def current_release(self) -> dict:
        """Active release, including ``evidence`` (check ``strong`` before
        treating ``send_with_caveats`` as verified)."""
        return self.http.request_json("GET", "/releases/current")

    # -- clusters (latest data, not for publishing) ------------------------

    def list_clusters(
        self,
        *,
        event_type: str | None = None,
        min_members: int = 2,
        order: str = "recent",
        limit: int = 20,
        offset: int = 0,
        cluster_version: str | None = None,
    ) -> dict:
        return self.http.request_json(
            "GET",
            "/clusters",
            params=_clean(
                event_type=event_type,
                min_members=min_members,
                order=order,
                limit=limit,
                offset=offset,
                cluster_version=cluster_version,
            ),
        )

    def get_cluster(self, cluster_id: str) -> dict:
        """Cluster with ``members``, ``story_plan`` and ``factsheet``."""
        return self.http.request_json("GET", f"/clusters/{cluster_id}")

    # -- content items (videos planned/produced per cluster) ---------------

    def cluster_content_items(self, cluster_id: str) -> dict:
        """Every live video of a cluster (PLANNED and READY) in match order:
        pre-match, in-match, post-match, then by the type's sequence.
        ``total`` plus items with position, format, stage, sequence,
        min_seconds, max_seconds."""
        return self.http.request_json("GET", f"/content/clusters/{cluster_id}/items")

    def content_item(self, item_id: str) -> dict:
        """One item in any status; 404 if the id does not exist. (``GET
        /content/items`` lists only READY, unexpired items, for producers.)"""
        return self.http.request_json("GET", f"/content/items/{item_id}")

    # -- videos (finished renders, newest first) ----------------------------
    # The service keeps no publish state: callers track what they uploaded.

    def list_videos(
        self,
        *,
        content_type: str | None = None,
        team_id: str | None = None,
        completed_after: str | None = None,
        due: bool | None = None,
        limit: int = 50,
        offset: int = 0,
    ) -> dict:
        """Latest COMPLETED video per content item: ``total``, ``items``
        (video_project_id, item_id, cluster_id, content_type, completed_at,
        match, file_path, ``schedule`` with publish_at / publish_expires_at /
        state / publish_status) and ``next_upload_at`` (earliest publish_at of
        the unpublished videos not yet due; null when none -- independent of
        ``due`` and paging). ``due=True`` keeps only the videos inside their
        upload window. ``completed_after`` is an ISO-8601 timestamp."""
        return self.http.request_json(
            "GET",
            "/videos",
            params=_clean(
                content_type=content_type,
                team_id=team_id,
                completed_after=completed_after,
                due="true" if due else None,
                limit=limit,
                offset=offset,
            ),
        )

    def get_video(self, video_project_id: str) -> dict:
        """Summary + ``file`` (size_bytes, sha256, duration_seconds, ...) and
        ``publish`` (title, description, tags, category_id, language,
        made_for_kids, thumbnail_url). 404 if no COMPLETED video."""
        return self.http.request_json("GET", f"/videos/{video_project_id}")

    def record_publication(
        self,
        video_project_id: str,
        youtube_video_id: str,
        published_at: str | None = None,
    ) -> dict:
        """Tells the service the video is on YouTube
        (``PUT /videos/{id}/publication``), so it stops listing it as due."""
        body = {"youtube_video_id": youtube_video_id}
        if published_at:
            body["published_at"] = published_at
        return self.http.request_json(
            "PUT", f"/videos/{video_project_id}/publication", json=body
        )

    def stream_video_file(self, video_project_id: str, *, range_header: str | None = None):
        """Open (streaming) response of the MP4; the caller must close it."""
        return self.http.request(
            "GET",
            f"/videos/{video_project_id}/file",
            headers={"Range": range_header} if range_header else {},
            stream=True,
            timeout=60,
        )

    # -- teams (latest cluster version) ------------------------------------

    def list_teams(self, *, limit: int = 200, offset: int = 0) -> dict:
        """``items``: team_id, cluster_count, by_event_type, last_published_at."""
        return self.http.request_json(
            "GET", "/teams", params=_clean(limit=limit, offset=offset)
        )

    def team_clusters(
        self,
        team_id: str,
        *,
        event_type: str | None = None,
        role: str | None = None,
        order: str = "recent",
        limit: int = 20,
        offset: int = 0,
    ) -> dict:
        """Clusters a team takes part in; each item carries its ``roles``
        (participant, club, origin, destination)."""
        return self.http.request_json(
            "GET",
            f"/teams/{team_id}/clusters",
            params=_clean(
                event_type=event_type,
                role=role,
                order=order,
                limit=limit,
                offset=offset,
            ),
        )

    # -- pipeline (read-only) ----------------------------------------------

    def pipeline_status(self) -> dict:
        return self.http.request_json("GET", "/pipeline/status")

    def health(self) -> dict:
        """No key needed."""
        return self.http.request_json("GET", "/health")


def _clean(**params) -> dict:
    return {k: v for k, v in params.items() if v is not None}
