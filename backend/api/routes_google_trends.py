from fastapi import APIRouter, Query

from .responses import MongoJSONResponse


def create_google_trends_router(service):
    router = APIRouter(prefix="/trends/google", tags=["google-trends"])

    @router.post("/sync")
    def sync_google_trends(
        geo: str | None = Query(default=None, pattern=r"^[A-Za-z]{2}$")
    ):
        # MongoJSONResponse, not a raw dict/list -- stored trend docs carry
        # ObjectId/datetime fields, and FastAPI's default jsonable_encoder
        # (run on any non-Response return value) doesn't know how to encode
        # those; every other route in this API wraps for the same reason
        # (see e.g. routes_video.py::list_channels).
        return MongoJSONResponse(service.sync(geo))

    @router.get("")
    def list_google_trends(
        geo: str | None = Query(default=None, pattern=r"^[A-Za-z]{2}$"),
        active: bool | None = True,
        limit: int = Query(default=100, ge=1, le=500),
    ):
        return MongoJSONResponse(service.list(geo=geo, active=active, limit=limit))

    return router
