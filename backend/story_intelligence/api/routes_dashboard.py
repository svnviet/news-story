"""Editorial dashboard endpoints: cluster listing/detail and durable-job
error/requeue. This is server-side logic lifted as-is from app.py's former
in-process routes -- same queries, same collections, now behind HTTP instead
of a direct Python import.

The manual/on-demand "Structured Plan" pipeline (entity/backfill.py's
Context-card projection, persistence/cluster_backfill.py's recalculate) was
removed -- see planning/facts-llm-migration.md. Fact identification is now
LLM-backed inside the automatic Layer 5 queue (facts/fact_sheet_service.py),
so there is no longer a separate manual step to trigger here."""

from datetime import datetime, timedelta, timezone

from bson import ObjectId
from bson.errors import InvalidId
from fastapi import APIRouter, HTTPException

from story_intelligence.repositories import ensure_indexes

from .responses import MongoJSONResponse

DASHBOARD_PAGE_SIZE = 20
JOB_QUEUES = ("cluster_jobs", "context_jobs", "verification_jobs", "script_jobs", "media_jobs")
VN_TZ = timezone(timedelta(hours=7))


def _day_filter_cutoff(day):
    """Start of "today" or "week" (Monday), in VN local time, as UTC."""
    now_vn = datetime.now(VN_TZ)
    if day == "today":
        start_vn = now_vn.replace(hour=0, minute=0, second=0, microsecond=0)
    elif day == "week":
        start_vn = (now_vn - timedelta(days=now_vn.weekday())).replace(hour=0, minute=0, second=0, microsecond=0)
    else:
        return None
    return start_vn.astimezone(timezone.utc)


def create_dashboard_router(pipeline, db) -> APIRouter:
    router = APIRouter()

    @router.get("/story-intelligence/dashboard")
    def dashboard(
        status: str | None = None,
        trend_level: str | None = None,
        category: str | None = None,
        script_status: str | None = None,
        day: str | None = None,
        page: int = 1,
    ):
        page = max(1, page)
        query = {k: v for k, v in (("status", status), ("trend.level", trend_level), ("category_id", category)) if v}
        day_cutoff = _day_filter_cutoff(day)
        if day_cutoff:
            query["last_activity_at"] = {"$gte": day_cutoff}
        clusters = pipeline.clusters.list(query, limit=500, sort=[("trend.score", -1), ("last_activity_at", -1)])
        cluster_map = {cluster["cluster_id"]: cluster for cluster in clusters}
        for membership in db.cluster_memberships.find(
            {"cluster_id": {"$in": list(cluster_map)}, "active": True}, {"cluster_id": 1, "source_id": 1}
        ):
            cluster = cluster_map.get(membership["cluster_id"])
            if cluster is not None and membership.get("source_id"):
                cluster.setdefault("source_ids", [])
                if membership["source_id"] not in cluster["source_ids"]:
                    cluster["source_ids"].append(membership["source_id"])
        latest_facts = {}
        for fact_sheet in db.fact_sheets.find(
            {"cluster_id": {"$in": list(cluster_map)}, "status": {"$ne": "superseded"}},
            {"cluster_id": 1, "revision": 1, "status": 1},
        ).sort([("cluster_id", 1), ("revision", -1)]):
            latest_facts.setdefault(fact_sheet["cluster_id"], fact_sheet)
        scripts_by_fact_sheet = {
            script["fact_sheet_id"]: script
            for script in db.script_projects.find(
                {"fact_sheet_id": {"$in": [sheet["_id"] for sheet in latest_facts.values()]}},
                {"fact_sheet_id": 1, "fact_sheet_revision": 1, "status": 1},
            )
        }
        for cluster in clusters:
            cluster["source_ids"] = sorted(cluster.get("source_ids", []))
            fact_sheet = latest_facts.get(cluster["cluster_id"])
            script = scripts_by_fact_sheet.get(fact_sheet["_id"]) if fact_sheet else None
            cluster["script_status"] = (
                script.get("status")
                if script
                else "insufficient_data" if fact_sheet and fact_sheet.get("status") == "insufficient_data" else "not_generated"
            )
        script_counts = {
            value: sum(cluster["script_status"] == value for cluster in clusters)
            for value in ("draft", "needs_rewrite", "insufficient_data", "not_generated")
        }
        if script_status:
            clusters = [cluster for cluster in clusters if cluster["script_status"] == script_status]
        total_clusters = len(clusters)
        total_pages = max(1, -(-total_clusters // DASHBOARD_PAGE_SIZE))
        page = min(page, total_pages)
        clusters = clusters[(page - 1) * DASHBOARD_PAGE_SIZE : page * DASHBOARD_PAGE_SIZE]
        stats = {
            "unprocessed": pipeline.sources.count_unclustered(pipeline.memberships),
            "clusters": db.story_clusters.count_documents({}),
            "developing": db.story_clusters.count_documents({"status": "developing"}),
            "trending": db.story_clusters.count_documents({"trend.level": {"$in": ["trending", "hot", "breaking"]}}),
            "review": db.cluster_memberships.count_documents({"active": True, "assignment_status": "review_required"}),
            "category_review": db.source_items.count_documents({"category_review_required": True}),
            "script_draft": script_counts["draft"],
            "script_review": script_counts["needs_rewrite"],
            "script_insufficient": script_counts["insufficient_data"],
        }
        categories = sorted(value for value in db.story_clusters.distinct("category_id") if value)
        return MongoJSONResponse(
            {
                "clusters": clusters,
                "stats": stats,
                "categories": categories,
                "page": page,
                "total_pages": total_pages,
                "total_clusters": total_clusters,
            }
        )

    @router.get("/story-intelligence/clusters/{cluster_id}/detail")
    def cluster_detail(cluster_id: str):
        cluster = pipeline.clusters.get(cluster_id)
        if not cluster:
            raise HTTPException(404, "Cluster not found")
        memberships = pipeline.memberships.list_for_cluster(cluster_id, include_items=True)
        legacy_fact_sheet = pipeline.facts.repository.get_latest(cluster_id)
        images = pipeline.cluster_service.images.list_for_cluster(cluster_id)
        legacy_script = (
            db.script_projects.find_one({"fact_sheet_id": legacy_fact_sheet["_id"]}, sort=[("created_at", -1)])
            if legacy_fact_sheet
            else None
        )
        video_job = db.cluster_video_jobs.find_one({"cluster_id": cluster_id})
        return MongoJSONResponse(
            {
                "cluster": cluster,
                "memberships": memberships,
                "images": images,
                "fact_sheet": legacy_fact_sheet,
                "script": legacy_script,
                "video_job": video_job,
            }
        )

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
