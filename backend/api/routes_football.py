import requests
from fastapi import APIRouter, HTTPException, Request
from fastapi.responses import StreamingResponse
from pipeline.football_publish import FootballPublishWorker, PublishNowRefused
from repositories import AutoPublishScheduleRepository, FootballVideoPublicationRepository
from services.football_cluster_service import FootballClusterService
from settings import Config

from .responses import MongoJSONResponse


def _upstream_error(exc: Exception) -> HTTPException:
    if isinstance(exc, requests.HTTPError) and exc.response is not None:
        status = exc.response.status_code
        # Our own auth to the sports service failing is a gateway problem,
        # not the caller's 401.
        return HTTPException(502 if status in (401, 403) else status, f"football service: {exc.response.text[:200]}")
    return HTTPException(502, f"football service unreachable: {exc}")


def create_football_router(pipeline) -> APIRouter:
    router = APIRouter()
    service = FootballClusterService(
        pipeline.sports_client,
        visible_teams=Config.FOOTBALL_VISIBLE_TEAMS,
        publications=FootballVideoPublicationRepository(pipeline.db),
        schedules=AutoPublishScheduleRepository(pipeline.db),
    )

    @router.get("/story-intelligence/football/videos")
    def list_videos(page: int = 1, status: str | None = None):
        """All finished videos with their YouTube state and (expected) upload
        time -- the football page's "Video" tab."""
        try:
            return MongoJSONResponse(service.list_all_videos(page=page, status=status))
        except requests.RequestException as exc:
            raise _upstream_error(exc) from exc

    @router.get("/story-intelligence/football/clusters")
    def list_clusters(
        page: int = 1,
        event_type: str | None = None,
        order: str = "recent",
        min_members: int = 2,
        team_id: str | None = None,
        role: str | None = None,
    ):
        try:
            return MongoJSONResponse(
                service.list_clusters(
                    page=page,
                    event_type=event_type,
                    order=order,
                    min_members=min_members,
                    team_id=team_id,
                    role=role,
                )
            )
        except requests.RequestException as exc:
            raise _upstream_error(exc) from exc

    @router.get("/story-intelligence/football/teams")
    def list_teams():
        try:
            return MongoJSONResponse(service.list_teams())
        except requests.RequestException as exc:
            raise _upstream_error(exc) from exc

    @router.get("/story-intelligence/football/stories")
    def list_stories(
        page: int = 1,
        validity: str | None = None,
        handoff: str | None = None,
        team_id: str | None = None,
    ):
        try:
            return MongoJSONResponse(
                service.list_stories(
                    page=page, validity=validity, handoff=handoff, team_id=team_id
                )
            )
        except requests.RequestException as exc:
            raise _upstream_error(exc) from exc

    @router.get("/story-intelligence/football/stories/{cluster_id}")
    def get_story(cluster_id: str):
        try:
            return MongoJSONResponse(service.get_story(cluster_id))
        except requests.RequestException as exc:
            raise _upstream_error(exc) from exc

    @router.get("/story-intelligence/football/clusters/{cluster_id}/videos")
    def cluster_videos(cluster_id: str):
        try:
            return MongoJSONResponse(service.cluster_videos(cluster_id))
        except requests.RequestException as exc:
            raise _upstream_error(exc) from exc

    @router.get("/story-intelligence/football/content-items/{item_id}")
    def content_item(item_id: str):
        try:
            return MongoJSONResponse(service.content_item(item_id))
        except requests.RequestException as exc:
            raise _upstream_error(exc) from exc

    @router.post("/story-intelligence/football/videos/{video_project_id}/publish-now")
    def publish_video_now(video_project_id: str):
        """Uploads a finished video to the football schedule's channel ahead
        of its publish_at time (public on YouTube as soon as it is processed)."""
        worker = FootballPublishWorker(
            pipeline.sports_client,
            pipeline.youtube_client,
            pipeline.db,
            public_url=Config.STORY_API_PUBLIC_URL,
        )
        try:
            return MongoJSONResponse(worker.publish_now(video_project_id))
        except PublishNowRefused as exc:
            raise HTTPException(409, str(exc)) from exc
        except requests.RequestException as exc:
            raise _upstream_error(exc) from exc

    @router.get("/story-intelligence/football/videos/{video_project_id}/file")
    def video_file(video_project_id: str, request: Request):
        """MP4 relayed from the sports service, so a caller (yb-integration)
        needs no key for it. Public like the cluster video file: see
        api/auth.py."""
        try:
            upstream = service.open_video_file(
                video_project_id, request.headers.get("range")
            )
        except requests.RequestException as exc:
            raise _upstream_error(exc) from exc

        def chunks():
            try:
                yield from upstream.iter_content(chunk_size=1024 * 256)
            finally:
                upstream.close()

        forwarded = {
            key: value
            for key, value in upstream.headers.items()
            if key.casefold() in {"content-length", "content-range", "accept-ranges"}
        }
        return StreamingResponse(
            chunks(),
            status_code=upstream.status_code,
            media_type="video/mp4",
            headers=forwarded,
        )

    @router.get("/story-intelligence/football/clusters/{cluster_id}")
    def get_cluster(cluster_id: str):
        try:
            return MongoJSONResponse(service.get_cluster(cluster_id))
        except requests.RequestException as exc:
            raise _upstream_error(exc) from exc

    return router
