"""Submit pipeline jobs and expose their durable status; never process jobs."""

from datetime import datetime, timezone

from job_worker import MANUAL_PRIORITY, enqueue_latest
from repositories import MembershipRepository, SourceItemRepository
from settings.exceptions import SourceItemNotFound


class PipelineJobSubmitter:
    def __init__(self, db):
        self.db = db
        self.items = SourceItemRepository(db)
        self.memberships = MembershipRepository(db)

    def submit_item(self, source_item_id) -> dict:
        item = self.items.get(source_item_id)
        if not item:
            raise SourceItemNotFound(str(source_item_id))
        snapshot = self.db.source_snapshots.find_one(
            {"source_item_id": item.get("source_item_key")},
            sort=[("normalization.normalized_at", -1)],
        )
        normalization = (snapshot or {}).get("normalization", {})
        enqueue_latest(
            self.db.cluster_jobs,
            {"source_item_id": item["_id"]},
            {
                "source_item_key": item.get("source_item_key"),
                "normalization_version": normalization.get("version"),
                "trigger": "api",
                "priority": MANUAL_PRIORITY,
            },
        )
        return self._item_job_view(
            self.db.cluster_jobs.find_one({"source_item_id": item["_id"]})
        )

    def submit_batch(self, limit=100) -> list[dict]:
        return [
            self.submit_item(item["_id"])
            for item in self.items.list_unclustered(self.memberships, limit)
        ]

    def submit_cluster_refresh(
        self, cluster_id: str, *, context_only=False, force=False
    ) -> dict:
        collection = self.db.context_jobs if context_only else self.db.verification_jobs
        enqueue_latest(
            collection,
            {"cluster_id": cluster_id},
            {"trigger": "manual", "force": force, "priority": MANUAL_PRIORITY},
        )
        job = collection.find_one({"cluster_id": cluster_id})
        return {
            "job_id": str(job["_id"]),
            "cluster_id": cluster_id,
            "status": "pending",
            "stage": "context" if context_only else "verification",
            "priority": job["priority"],
            "queued_at": job["queued_at"],
        }

    def get_job_status(self, job_id: str) -> dict | None:
        mongo_id = self._mongo_id(job_id)
        cluster_job = self.db.cluster_jobs.find_one({"_id": mongo_id})
        verification_job = self.db.verification_jobs.find_one({"_id": mongo_id})
        context_job = self.db.context_jobs.find_one({"_id": mongo_id})
        job = cluster_job or verification_job or context_job
        if not job:
            return None

        cluster_id = (
            (cluster_job.get("result") or {}).get("cluster_id")
            if cluster_job
            else job.get("cluster_id")
        )
        view = (
            self._item_job_view(cluster_job)
            if cluster_job
            else {
                "job_id": str(job["_id"]),
                "cluster_id": cluster_id,
                "status": job.get("status", "pending"),
                "priority": job.get("priority", 0),
                "queued_at": job.get("queued_at"),
                "stages": {
                    "clustering": "completed",
                    "verification": "not_queued",
                    "context": "not_queued",
                },
            }
        )
        if cluster_id:
            verification_job = self.db.verification_jobs.find_one(
                {"cluster_id": cluster_id}
            )
            context_job = self.db.context_jobs.find_one({"cluster_id": cluster_id})
            view["cluster_id"] = cluster_id
            view["stages"]["verification"] = (verification_job or {}).get(
                "status", "not_queued"
            )
            view["stages"]["context"] = (context_job or {}).get("status", "not_queued")
            sheet = self.db.fact_sheets.find_one(
                {"cluster_id": cluster_id}, sort=[("revision", -1)]
            )
            if sheet:
                view["fact_sheet_id"] = sheet["_id"]
                view["fact_sheet_revision"] = sheet["revision"]
        view["status"] = self._overall_status(view["stages"])
        return view

    @staticmethod
    def _item_job_view(job) -> dict:
        return {
            "job_id": str(job["_id"]),
            "source_item_id": str(job["source_item_id"]),
            "status": job.get("status", "pending"),
            "priority": job.get("priority", 0),
            "stages": {
                "clustering": job.get("status", "pending"),
                "verification": "not_queued",
                "context": "not_queued",
            },
            "queued_at": job.get("queued_at", datetime.now(timezone.utc)),
        }

    @staticmethod
    def _overall_status(stages: dict[str, str]) -> str:
        values = set(stages.values())
        if values & {"failed", "missing", "ineligible", "review_required"}:
            return "failed"
        if stages.get("context") in {"completed", "insufficient_data"}:
            return stages["context"]
        if "processing" in values:
            return "processing"
        return "queued"

    @staticmethod
    def _mongo_id(value):
        from repositories.source_item_repository import mongo_id

        return mongo_id(value)
