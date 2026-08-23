"""Editorial dashboard endpoints: cluster listing/detail and durable-job
error/requeue. This is server-side logic lifted as-is from app.py's former
in-process routes -- same queries, same collections, now behind HTTP instead
of a direct Python import.

The manual/on-demand "Structured Plan" pipeline (entity/backfill.py's
Context-card projection, persistence/cluster_backfill.py's recalculate) was
removed -- see planning/facts-llm-migration.md. Fact identification is now
LLM-backed inside the automatic Layer 5 queue (facts/fact_sheet_service.py),
so there is no longer a separate manual step to trigger here."""

from datetime import datetime, timezone

from bson import ObjectId
from bson.errors import InvalidId
from fastapi import APIRouter, HTTPException

from repositories import ensure_indexes
from services.dashboard_service import DashboardService

from .responses import MongoJSONResponse

JOB_QUEUES = ("cluster_jobs", "context_jobs", "verification_jobs", "script_jobs", "media_jobs")


def create_dashboard_router(pipeline) -> APIRouter:
    router = APIRouter()
    db = pipeline.db
    dashboard_service = DashboardService(pipeline)

    @router.get("/story-intelligence/dashboard")
    def dashboard(
        status: str | None = None,
        trend_level: str | None = None,
        category: str | None = None,
        script_status: str | None = None,
        date_from: str | None = None,
        date_to: str | None = None,
        added_from: str | None = None,
        added_to: str | None = None,
        page: int = 1,
    ):
        return MongoJSONResponse(
            dashboard_service.list_clusters(
                status=status,
                trend_level=trend_level,
                category=category,
                script_status=script_status,
                date_from=date_from,
                date_to=date_to,
                added_from=added_from,
                added_to=added_to,
                page=page,
            )
        )

    @router.get("/story-intelligence/clusters/{cluster_id}/detail")
    def cluster_detail(cluster_id: str):
        detail = dashboard_service.cluster_detail(cluster_id)
        if not detail:
            raise HTTPException(404, "Cluster not found")
        return MongoJSONResponse(detail)

    @router.get("/story-intelligence/jobs/errors")
    def job_errors():
        recent_errors = []
        for queue_name in JOB_QUEUES:
            for job in (
                db[queue_name]
                .find(
                    {"status": "failed"},
                    {"cluster_id": 1, "source_item_id": 1, "last_error": 1, "attempts": 1, "finished_at": 1},
                )
                .sort("finished_at", -1)
                .limit(5)
            ):
                recent_errors.append(
                    {
                        "queue": queue_name,
                        "identity": job.get("cluster_id") or job.get("source_item_id") or str(job["_id"]),
                        "at": job.get("finished_at"),
                        "error": job.get("last_error"),
                        "attempts": job.get("attempts", 0),
                        "job_id": str(job["_id"]),
                    }
                )
        recent_errors.sort(key=lambda row: row["at"] or datetime.min.replace(tzinfo=timezone.utc), reverse=True)
        return MongoJSONResponse(recent_errors[:15])

    @router.post("/story-intelligence/jobs/{queue}/{job_id}/requeue")
    def job_requeue(queue: str, job_id: str):
        if queue not in JOB_QUEUES:
            raise HTTPException(400, "Invalid queue")
        try:
            object_id = ObjectId(job_id)
        except InvalidId:
            raise HTTPException(404, "Job not found")
        result = db[queue].update_one(
            {"_id": object_id, "status": "failed"},
            {"$set": {"status": "pending", "attempts": 0, "last_error": None}},
        )
        if not result.matched_count:
            raise HTTPException(404, "Job not found or not in failed state")
        return MongoJSONResponse({"requeued": True})

    @router.post("/story-intelligence/admin/ensure-indexes")
    def admin_ensure_indexes():
        ensure_indexes(db)
        return MongoJSONResponse({"ok": True})

    return router
