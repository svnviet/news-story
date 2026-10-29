"""Operational snapshot of the whole pipeline -- cluster/group/video/
publication/auto-publish/job-queue counts in one read-only call, for the
System Stats dashboard (frontend/src/pages/SystemStats.tsx).

Deliberately separate from DashboardService: that one filters/paginates
individual clusters for an editor to review one at a time; this one is
ops-level visibility across the *whole* system (how many of everything,
right now) and never returns a single cluster's own data.

Every number here is a plain count_documents/aggregate call against the
collection it reports on -- same "query the collection directly, no
dedicated repository for a cross-cutting read" precedent already set by
api/routes_dashboard.py's own job_errors/list_jobs (JOB_QUEUES)."""

from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta, timezone

from .ttl_cache import TTLCache

VN_TZ = timezone(timedelta(hours=7))

# Mirrors JOB_QUEUES in api/routes_dashboard.py -- duplicated rather than
# imported so this service never depends on the api/ layer (backend/
# CLAUDE.md: api/ -> services/ -> repositories/+clients/, never the other
# way).
JOB_QUEUES = (
    "cluster_jobs",
    "context_jobs",
    "verification_jobs",
    "script_jobs",
    "media_jobs",
)


class SystemStatsService:
    def __init__(self, db):
        self.db = db
        # ~16 full-collection counts/aggregates (~3s cold on 140k+ clusters
        # and 170k+ jobs); an ops snapshot doesn't need to be fresher than this.
        self._cache = TTLCache(ttl_seconds=30)

    @staticmethod
    def _counts_by(collection, field, match=None):
        """{field_value: count} across the whole collection (or the subset
        matching `match`) -- one aggregate call instead of one
        count_documents call per possible status, so this doesn't need to
        know every status value a field can ever hold up front, and a new
        status (e.g. a future pipeline stage) shows up automatically."""
        cursor = collection.aggregate(
            [
                *([{"$match": match}] if match else []),
                {"$group": {"_id": f"${field}", "count": {"$sum": 1}}},
            ]
        )
        return {(row["_id"] or "unknown"): row["count"] for row in cursor}

    def snapshot(self) -> dict:
        return self._cache.get_or_compute("snapshot", self._compute_snapshot)

    def _compute_snapshot(self) -> dict:
        today_vn = datetime.now(VN_TZ).strftime("%Y-%m-%d")
        start_of_day_utc = datetime.now(timezone.utc).replace(
            hour=0, minute=0, second=0, microsecond=0
        )
        clusters = self.db.story_clusters
        publications = self.db.cluster_publications
        schedules = self.db.auto_publish_schedules

        # The cluster and job-queue scans are the slow ones (full-collection
        # on 140k+ / 170k+ docs, ~0.3-0.5s each); run them concurrently
        # instead of back to back. Everything else is small.
        with ThreadPoolExecutor(max_workers=8) as pool:
            f_total = pool.submit(clusters.count_documents, {})
            f_by_status = pool.submit(self._counts_by, clusters, "status")
            f_groups = pool.submit(clusters.count_documents, {"is_group": True})
            f_folded = pool.submit(
                clusters.count_documents, {"folded_into_group_id": {"$exists": True}}
            )
            f_queues = {
                queue_name: pool.submit(self._counts_by, self.db[queue_name], "status")
                for queue_name in JOB_QUEUES
            }
            cluster_stats = {
                "total": f_total.result(),
                "by_status": f_by_status.result(),
                # pipeline/grouping/ -- a synthetic cluster materialized
                # from several same-event clusters (see
                # GroupMaterializer), vs. an original cluster already
                # folded into one.
                "materialized_groups": f_groups.result(),
                "folded_into_group": f_folded.result(),
            }
            job_queue_stats = {name: f.result() for name, f in f_queues.items()}

        return {
            "generated_at": datetime.now(timezone.utc),
            "clusters": cluster_stats,
            "cluster_groups": {
                "by_status": self._counts_by(self.db.cluster_groups, "status"),
            },
            "video_jobs": {
                "total": self.db.cluster_video_jobs.count_documents({}),
                "by_status": self._counts_by(self.db.cluster_video_jobs, "status"),
            },
            "publications": {
                "by_status": self._counts_by(publications, "status"),
                "published_today": publications.count_documents(
                    {"status": "published", "published_at": {"$gte": start_of_day_utc}}
                ),
            },
            "auto_publish": {
                "schedules_total": schedules.count_documents({}),
                "schedules_enabled": schedules.count_documents({"enabled": True}),
                # "date" is VN-calendar, same as
                # pipeline/auto_publish/worker.py's own slot keying -- a
                # slot for "today" always means today in VN time, not UTC.
                "slots_today_by_status": self._counts_by(
                    self.db.auto_publish_slots, "status", match={"date": today_vn}
                ),
            },
            "job_queues": job_queue_stats,
        }
