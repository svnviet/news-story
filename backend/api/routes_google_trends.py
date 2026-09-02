from fastapi import APIRouter, Query


def create_google_trends_router(service):
    router = APIRouter(prefix="/trends/google", tags=["google-trends"])

    @router.post("/sync")
    def sync_google_trends(
        geo: str | None = Query(default=None, pattern=r"^[A-Za-z]{2}$")
    ):
        return service.sync(geo)

    @router.get("")
    def list_google_trends(
        geo: str | None = Query(default=None, pattern=r"^[A-Za-z]{2}$"),
        active: bool | None = True,
        limit: int = Query(default=100, ge=1, le=500),
    ):
        return service.list(geo=geo, active=active, limit=limit)

    return router
