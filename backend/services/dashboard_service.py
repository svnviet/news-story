"""Editorial dashboard read-model assembly: cluster listing/detail joins
across clusters, memberships, fact sheets, scripts, images and video jobs.
Split out of api/routes_dashboard.py so the route layer stays a thin HTTP
shell over pipeline/service calls instead of querying collections itself."""

from datetime import datetime, timedelta, timezone

DASHBOARD_PAGE_SIZE = 20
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


class DashboardService:
    def __init__(self, pipeline):
        self.pipeline = pipeline
        self.db = pipeline.db

    def list_clusters(self, status=None, trend_level=None, category=None, script_status=None, day=None, page=1):
        page = max(1, page)
        query = {k: v for k, v in (("status", status), ("trend.level", trend_level), ("category_id", category)) if v}
        day_cutoff = _day_filter_cutoff(day)
        if day_cutoff:
            query["last_activity_at"] = {"$gte": day_cutoff}
        clusters = self.pipeline.clusters.list(query, limit=500, sort=[("trend.score", -1), ("last_activity_at", -1)])
        cluster_map = {cluster["cluster_id"]: cluster for cluster in clusters}
        for membership in self.db.cluster_memberships.find(
            {"cluster_id": {"$in": list(cluster_map)}, "active": True}, {"cluster_id": 1, "source_id": 1}
        ):
            cluster = cluster_map.get(membership["cluster_id"])
            if cluster is not None and membership.get("source_id"):
                cluster.setdefault("source_ids", [])
                if membership["source_id"] not in cluster["source_ids"]:
                    cluster["source_ids"].append(membership["source_id"])
        latest_facts = {}
        for fact_sheet in self.db.fact_sheets.find(
            {"cluster_id": {"$in": list(cluster_map)}, "status": {"$ne": "superseded"}},
            {"cluster_id": 1, "revision": 1, "status": 1},
        ).sort([("cluster_id", 1), ("revision", -1)]):
            latest_facts.setdefault(fact_sheet["cluster_id"], fact_sheet)
        scripts_by_fact_sheet = {
            script["fact_sheet_id"]: script
            for script in self.db.script_projects.find(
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
            "unprocessed": self.pipeline.sources.count_unclustered(self.pipeline.memberships),
            "clusters": self.db.story_clusters.count_documents({}),
            "developing": self.db.story_clusters.count_documents({"status": "developing"}),
            "trending": self.db.story_clusters.count_documents({"trend.level": {"$in": ["trending", "hot", "breaking"]}}),
            "review": self.db.cluster_memberships.count_documents({"active": True, "assignment_status": "review_required"}),
            "category_review": self.db.source_items.count_documents({"category_review_required": True}),
            "script_draft": script_counts["draft"],
            "script_review": script_counts["needs_rewrite"],
            "script_insufficient": script_counts["insufficient_data"],
        }
        categories = sorted(value for value in self.db.story_clusters.distinct("category_id") if value)
        return {
            "clusters": clusters,
            "stats": stats,
            "categories": categories,
            "page": page,
            "total_pages": total_pages,
            "total_clusters": total_clusters,
        }

    def cluster_detail(self, cluster_id):
        cluster = self.pipeline.clusters.get(cluster_id)
        if not cluster:
            return None
        memberships = self.pipeline.memberships.list_for_cluster(cluster_id, include_items=True)
        legacy_fact_sheet = self.pipeline.facts.repository.get_latest(cluster_id)
        images = self.pipeline.cluster_service.images.list_for_cluster(cluster_id)
        legacy_script = (
            self.db.script_projects.find_one({"fact_sheet_id": legacy_fact_sheet["_id"]}, sort=[("created_at", -1)])
            if legacy_fact_sheet
            else None
        )
        video_job = self.pipeline.video_jobs.get(cluster_id)
        verification = self.pipeline.cluster_service.evaluate_cluster(cluster_id)
        return {
            "cluster": cluster,
            "memberships": memberships,
            "images": images,
            "fact_sheet": legacy_fact_sheet,
            "script": legacy_script,
            "video_job": video_job,
            "verification": verification,
        }
