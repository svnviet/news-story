import requests
from fastapi import APIRouter, HTTPException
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
        pipeline.sports_client, visible_teams=Config.FOOTBALL_VISIBLE_TEAMS
    )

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

    @router.get("/story-intelligence/football/clusters/{cluster_id}")
    def get_cluster(cluster_id: str):
        try:
            return MongoJSONResponse(service.get_cluster(cluster_id))
        except requests.RequestException as exc:
            raise _upstream_error(exc) from exc

    return router
