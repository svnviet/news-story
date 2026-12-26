"""Editorial dashboard read-model assembly: cluster listing/detail joins
across clusters, memberships, fact sheets, scripts, images and video jobs.
Split out of api/routes_dashboard.py so the route layer stays a thin HTTP
shell over pipeline/service calls instead of querying collections itself."""

from datetime import datetime, timedelta, timezone

from repositories.cluster_category_repository import ClusterCategoryMapRepository

from .ttl_cache import TTLCache

DASHBOARD_PAGE_SIZE = 20
VN_TZ = timezone(timedelta(hours=7))

# The cluster list and the cluster-group screens show disjoint data: a group's
# synthetic cluster (is_group) and the original clusters folded into it
# (folded_into_group_id) belong to the group screen only. $exists: False (not
# == None) matches how ClusterRepository.unset frees a cluster from a group.
UNGROUPED_CLUSTERS = {
    "is_group": {"$ne": True},
    "folded_into_group_id": {"$exists": False},
}


def _parse_vn_date(value, end_of_day=False):
    dt = datetime.strptime(value, "%Y-%m-%d")
    if end_of_day:
        dt = dt.replace(hour=23, minute=59, second=59, microsecond=999999)
    return dt.replace(tzinfo=VN_TZ)


def _resolve_date_range(date_from, date_to):
    """Inclusive [from, to] window, in VN local time, returned as UTC
    datetimes. Defaults to the last 1 day when a bound is omitted -- e.g.
    neither given -> (now - 1 day, now); only date_to given -> (date_to - 1
    day, date_to)."""
    now_vn = datetime.now(VN_TZ)
    end_vn = _parse_vn_date(date_to, end_of_day=True) if date_to else now_vn
    start_vn = _parse_vn_date(date_from) if date_from else (end_vn - timedelta(days=1))
    return start_vn.astimezone(timezone.utc), end_vn.astimezone(timezone.utc)


class DashboardService:
    def __init__(self, pipeline):
        self.pipeline = pipeline
        self.db = pipeline.db
        self._cache = TTLCache(ttl_seconds=60)

    def list_clusters(
        self,
        status=None,
        trend_level=None,
        category=None,
        script_status=None,
        date_from=None,
        date_to=None,
        added_from=None,
        added_to=None,
        min_articles=None,
        page=1,
    ):
        page = max(1, page)
        start_utc, end_utc = _resolve_date_range(date_from, date_to)
        query = {
            k: v
            for k, v in (
                ("status", status),
                ("trend.level", trend_level),
                ("category_id", category),
            )
            if v
        }
        if not status:
            # No status explicitly requested -- default to open work only.
            # "closed"/"merged" clusters (a naturally stale story, a
            # same-event group's reconcile loop dissolving it below 2
            # members, or a manual merge) otherwise still surface here as
            # long as last_activity_at falls in the date window, piling up
            # as same-titled duplicates of whatever absorbed/superseded
            # them.
            query["status"] = {"$nin": ["closed", "merged"]}
        if min_articles:
            query["article_count"] = {"$gte": min_articles}
        query["last_activity_at"] = {"$gte": start_utc, "$lte": end_utc}
        query.update(UNGROUPED_CLUSTERS)
        # Separate from the date_from/date_to filter above (which is about
        # each member's own published_at range) -- this one is about when a
        # member last *joined* the cluster (last_added_at), the freshness
        # signal. Off by default (date_from/date_to always applies a 1-day
        # window even unset; this one only filters when actually given), so
        # it doesn't hide clusters whose last_added_at hasn't been
        # backfilled yet on older data.
        if added_from or added_to:
            added_start_utc, added_end_utc = _resolve_date_range(added_from, added_to)
            query["last_added_at"] = {"$gte": added_start_utc, "$lte": added_end_utc}
        # The 500-cluster fetch, its script-status join and the total count
        # are the expensive part (~2s cold on a wide window) and depend only
        # on the filters, not the page, so they're cached briefly; paging and
        # filter-tweaks that keep the same query then reuse them. Only the
        # current page gets the per-row display joins below.
        base_key = (
            "list", status, trend_level, category, min_articles,
            date_from, date_to, added_from, added_to,
        )

        def load_base():
            fetched = self.pipeline.clusters.list(
                query, limit=500, sort=[("trend.score", -1), ("last_activity_at", -1)]
            )
            statuses = self._script_statuses([c["cluster_id"] for c in fetched])
            return (
                fetched,
                statuses,
                self.db.story_clusters.count_documents(query),
            )

        fetched, script_status_by_cluster, real_total = self._cache.get_or_compute(
            base_key, load_base
        )
        # Shallow copies: the cached docs must not pick up per-request fields.
        clusters = [dict(cluster) for cluster in fetched]
        for cluster in clusters:
            cluster["script_status"] = script_status_by_cluster[cluster["cluster_id"]]
        script_counts = {
            value: sum(cluster["script_status"] == value for cluster in clusters)
            for value in (
                "READY_FOR_WRITER",
                "NEEDS_REVIEW",
                "INSUFFICIENT",
                "not_generated",
            )
        }
        if script_status:
            clusters = [
                cluster
                for cluster in clusters
                if cluster["script_status"] == script_status
            ]
            # script_status is a joined/computed field (fact_sheets +
            # script_plans), not stored on the cluster document itself, so
            # an exact global total for this filter would need to join
            # every matching cluster, not just the up-to-500 fetched above
            # -- out of scope for now, same 500-cap caveat as before this
            # fix. Falls back to counting within the already-fetched pool.
            total_clusters = len(clusters)
        else:
            # A real count independent of the `list(..., limit=500)` fetch
            # above -- that fetch exists to build this page's join data
            # cheaply, not to define "how many clusters exist". Using
            # len(clusters) here used to silently cap the displayed total
            # (and total_pages) at exactly 500 whenever the real count was
            # >= 500, e.g. reporting 500 total clusters for a filter that
            # actually matches 10,000+ -- confirmed live on
            # date_from=2026-01-09&category=kinh-doanh (developing count
            # alone was 10,103). Pages beyond the top 500 (by trend score)
            # are still unreachable until the fetch/pagination itself is
            # redesigned off the 500 cap -- this only fixes the count.
            total_clusters = real_total
        total_pages = max(1, -(-total_clusters // DASHBOARD_PAGE_SIZE))
        page = min(page, total_pages)
        clusters = clusters[
            (page - 1) * DASHBOARD_PAGE_SIZE : page * DASHBOARD_PAGE_SIZE
        ]
        self._attach_display_fields(clusters)
        # Scope shared by every tile below: category + date range, the two
        # filters that aren't themselves a tile's own breakdown dimension.
        # status/trend_level/script_status stay out of this scope -- ANDing
        # e.g. status=closed into the "Đang phát triển" tile would just
        # zero it out instead of narrowing it.
        cluster_scope = {
            "last_activity_at": {"$gte": start_utc, "$lte": end_utc},
            **UNGROUPED_CLUSTERS,
        }
        if category:
            cluster_scope["category_id"] = category

        def cluster_count(extra):
            return self.db.story_clusters.count_documents({**cluster_scope, **extra})

        item_scope = {"first_seen_at": {"$gte": start_utc, "$lte": end_utc}}
        if category:
            item_scope["category_id"] = category

        def review_count():
            scoped_cluster_ids = self.db.story_clusters.distinct(
                "cluster_id", cluster_scope
            )
            return self.db.cluster_memberships.count_documents(
                {
                    "active": True,
                    "assignment_status": "review_required",
                    "cluster_id": {"$in": scoped_cluster_ids},
                }
            )

        # These tile counts depend only on the date/category filters (the
        # window is rolling, so key on the raw params, not the resolved
        # datetimes) and are a few seconds cold; a short cache keeps filter
        # tweaks and reloads instant. status/trend/script filters don't
        # affect them (see the scope comment above).
        scope_key = (date_from, date_to, category)

        def cached(name, compute):
            return self._cache.get_or_compute((name, *scope_key), compute)

        stats = {
            "unprocessed": cached(
                "unprocessed",
                lambda: self.pipeline.sources.count_unclustered(
                    self.pipeline.memberships, extra_query=item_scope
                ),
            ),
            "clusters": total_clusters,
            "developing": cached(
                "developing", lambda: cluster_count({"status": "developing"})
            ),
            "trending": cached(
                "trending",
                lambda: cluster_count(
                    {"trend.level": {"$in": ["trending", "hot", "breaking"]}}
                ),
            ),
            "review": cached("review", review_count),
            "category_review": cached(
                "category_review",
                lambda: self.db.source_items.count_documents(
                    {**item_scope, "category_review_required": True}
                ),
            ),
            "script_ready": script_counts["READY_FOR_WRITER"],
            "script_needs_review": script_counts["NEEDS_REVIEW"],
            "script_insufficient": script_counts["INSUFFICIENT"],
        }
        categories = self._cache.get_or_compute(
            ("categories",),
            lambda: sorted(
                value
                for value in self.db.story_clusters.distinct("category_id")
                if value
            ),
        )
        return {
            "clusters": clusters,
            "stats": stats,
            "categories": categories,
            "page": page,
            "total_pages": total_pages,
            "total_clusters": total_clusters,
        }

    def _script_statuses(self, cluster_ids):
        """cluster_id -> "READY_FOR_WRITER"/"NEEDS_REVIEW"/... from each
        cluster's latest fact sheet and its script plan."""
        latest_facts = {}
        for fact_sheet in self.db.fact_sheets.find(
            {"cluster_id": {"$in": cluster_ids}, "status": {"$ne": "superseded"}},
            {"cluster_id": 1, "revision": 1, "status": 1},
        ).sort([("cluster_id", 1), ("revision", -1)]):
            latest_facts.setdefault(fact_sheet["cluster_id"], fact_sheet)
        plans_by_fact_sheet = {
            plan["fact_sheet_id"]: plan
            for plan in self.db.script_plans.find(
                {
                    "fact_sheet_id": {
                        "$in": [sheet["_id"] for sheet in latest_facts.values()]
                    }
                },
                {"fact_sheet_id": 1, "fact_sheet_revision": 1, "status": 1},
            )
        }
        statuses = {}
        for cluster_id in cluster_ids:
            fact_sheet = latest_facts.get(cluster_id)
            plan = plans_by_fact_sheet.get(fact_sheet["_id"]) if fact_sheet else None
            statuses[cluster_id] = (
                plan.get("status")
                if plan
                else (
                    "INSUFFICIENT"
                    if fact_sheet and fact_sheet.get("status") == "insufficient_data"
                    else "not_generated"
                )
            )
        return statuses

    def _attach_display_fields(self, clusters):
        """Per-row joins (sources, categories, video job) -- run on the
        current page only, not the whole 500-cluster pool."""
        cluster_ids = [cluster["cluster_id"] for cluster in clusters]
        cluster_map = {cluster["cluster_id"]: cluster for cluster in clusters}
        for membership in self.db.cluster_memberships.find(
            {"cluster_id": {"$in": cluster_ids}, "active": True},
            {"cluster_id": 1, "source_id": 1},
        ):
            cluster = cluster_map.get(membership["cluster_id"])
            if cluster is not None and membership.get("source_id"):
                cluster.setdefault("source_ids", [])
                if membership["source_id"] not in cluster["source_ids"]:
                    cluster["source_ids"].append(membership["source_id"])
        video_jobs_by_cluster = {
            job["cluster_id"]: job
            for job in self.db.cluster_video_jobs.find(
                {"cluster_id": {"$in": cluster_ids}},
                {"cluster_id": 1, "status": 1, "completed_at": 1, "published_at": 1},
            )
        }
        cluster_category_ids = ClusterCategoryMapRepository(
            self.db
        ).category_ids_by_cluster(cluster_ids)
        for cluster in clusters:
            cluster["cluster_category_ids"] = sorted(
                cluster_category_ids.get(cluster["cluster_id"], [])
            )
            cluster["source_ids"] = sorted(cluster.get("source_ids", []))
            # For the list view: has a video been generated yet (completed_at
            # set once VIDEO_READY -- "created"), and has it gone out on
            # YouTube yet (published_at, set only on PUBLISHED)?
            video_job = video_jobs_by_cluster.get(cluster["cluster_id"])
            cluster["video_status"] = video_job.get("status") if video_job else None
            cluster["video_created_at"] = (
                video_job.get("completed_at") if video_job else None
            )
            cluster["youtube_published_at"] = (
                video_job.get("published_at") if video_job else None
            )

    def google_trends_review(self, *, review_only=False, min_abs_impact=0, limit=200):
        matches = list(
            self.db.google_trend_matches.find({"active": True})
            .sort([("matched_at", -1)])
            .limit(max(1, min(int(limit), 500)))
        )
        cluster_ids = {match["cluster_id"] for match in matches}
        clusters = {
            cluster["cluster_id"]: cluster
            for cluster in self.db.story_clusters.find(
                {"cluster_id": {"$in": list(cluster_ids)}}
            )
        }
        trend_cluster_counts = {}
        for match in matches:
            trend_cluster_counts[match["trend_id"]] = trend_cluster_counts.get(match["trend_id"], 0) + 1
        assisted_counts = {
            cluster_id: self.db.cluster_memberships.count_documents(
                {
                    "cluster_id": cluster_id,
                    "active": True,
                    "reason_codes": "GOOGLE_TREND_MATCH",
                }
            )
            for cluster_id in cluster_ids
        }
        rows = []
        for match in matches:
            cluster = clusters.get(match["cluster_id"])
            if not cluster:
                continue
            trend = cluster.get("trend") or {}
            google_signal = cluster.get("google_trends") or {}
            organic_score = float(trend.get("organic_score", trend.get("score", 0)))
            google_score = float(
                trend.get("google_trends_score", google_signal.get("signal_score", 0))
            )
            final_score = float(trend.get("score", organic_score))
            impact = round(final_score - organic_score, 2)
            cluster_count = trend_cluster_counts[match["trend_id"]]
            flags = []
            if match.get("match_score", 0) < 0.75:
                flags.append("LOW_MATCH_CONFIDENCE")
            if abs(impact) >= 5:
                flags.append("HIGH_RANKING_IMPACT")
            if cluster_count > 3:
                flags.append("TREND_MATCHES_MANY_CLUSTERS")
            if trend.get("score_version") != "trend-v2-google":
                flags.append("RANKING_NOT_RECALCULATED")
            if review_only and not flags:
                continue
            if abs(impact) < float(min_abs_impact):
                continue
            rows.append(
                {
                    "trend_id": match["trend_id"],
                    "keyword": match["keyword"],
                    "geo": match.get("geo", "VN"),
                    "google_trends_url": self.pipeline.google_trends.client.explore_url(
                        match["keyword"], match.get("geo", "VN")
                    ),
                    "cluster_id": cluster["cluster_id"],
                    "cluster_title": cluster.get("canonical_title", ""),
                    "cluster_status": cluster.get("status", "developing"),
                    "article_count": cluster.get("article_count", 0),
                    "match_score": match.get("match_score", 0),
                    "matched_terms": match.get("matched_terms", []),
                    "traffic_value": match.get("traffic_value", 0),
                    "organic_score": organic_score,
                    "google_score": google_score,
                    "final_score": final_score,
                    "ranking_impact": impact,
                    "google_weight": trend.get("google_trends_weight", 0),
                    "assisted_membership_count": assisted_counts.get(cluster["cluster_id"], 0),
                    "clusters_for_trend": cluster_count,
                    "review_flags": flags,
                    "matched_at": match.get("matched_at"),
                }
            )
        rows.sort(key=lambda row: (abs(row["ranking_impact"]), row["traffic_value"]), reverse=True)
        promoted = sum(row["organic_score"] < 50 <= row["final_score"] for row in rows)
        return {
            "summary": {
                "matches": len(rows),
                "trends": len({row["trend_id"] for row in rows}),
                "clusters": len({row["cluster_id"] for row in rows}),
                "assisted_memberships": sum(assisted_counts.values()),
                "average_abs_impact": round(
                    sum(abs(row["ranking_impact"]) for row in rows) / len(rows), 2
                ) if rows else 0,
                "promoted_to_trending": promoted,
            },
            "rows": rows,
        }

    def _member_cluster_memberships(self, cluster):
        """Articles of a synthetic cluster (a gov document cluster or a group):
        it owns none itself, they live on its member clusters. Each one is
        tagged with the member cluster it comes from and is read-only here --
        removing it is done on that member cluster."""
        member_ids = [m for m in (cluster.get("member_cluster_ids") or []) if m != cluster["cluster_id"]]
        titles = {
            c["cluster_id"]: c.get("canonical_title")
            for c in self.pipeline.clusters.list({"cluster_id": {"$in": member_ids}}, limit=len(member_ids) or 1)
        }
        rows = []
        for member_id in member_ids:
            for membership in self.pipeline.memberships.list_for_cluster(member_id, include_items=True):
                membership["via_cluster_id"] = member_id
                membership["via_cluster_title"] = titles.get(member_id)
                rows.append(membership)
        rows.sort(key=lambda m: str(m.get("published_at") or ""), reverse=True)
        return rows

    def cluster_detail(self, cluster_id):
        cluster = self.pipeline.clusters.get(cluster_id)
        if not cluster:
            return None
        memberships = self.pipeline.memberships.list_for_cluster(
            cluster_id, include_items=True
        )
        if cluster.get("is_group") or cluster.get("member_cluster_ids"):
            memberships = memberships + self._member_cluster_memberships(cluster)
        landing = self.pipeline.get_landing_url(cluster_id)
        landing_url = landing[0] if landing else None
        # Same link that goes into the published video's description (see
        # docs/youtube-shorts-cta-link.md) -- shown here too so an editor can
        # see/copy it before the video is even uploaded. get_or_create means
        # repeat page loads reuse the stored shortlink instead of minting a
        # new one each time.
        cta_link = self.pipeline.build_youtube_cta_link(cluster_id)
        legacy_fact_sheet = self.pipeline.facts.repository.get_latest(cluster_id)
        images = self.pipeline.cluster_service.images.list_for_cluster(cluster_id)
        script_plan = self.pipeline.script_plans.get_latest_for_cluster(cluster_id)
        video_job = self.pipeline.video_jobs.get(cluster_id)
        publications = list(
            self.db.cluster_publications.find({"cluster_id": cluster_id}).sort(
                "created_at", 1
            )
        )
        verification = self.pipeline.cluster_service.evaluate_cluster(cluster_id)
        return {
            "cluster": cluster,
            "memberships": memberships,
            "landing_url": landing_url,
            "cta_link": cta_link,
            "images": images,
            "fact_sheet": legacy_fact_sheet,
            "script_plan": script_plan,
            "video_job": video_job,
            "publications": publications,
            "verification": verification,
        }
