"""Finds the best eligible cluster for the next auto-publish slot."""


def find_eligible_cluster(
    db,
    *,
    min_articles,
    min_images,
    excluded_cluster_ids,
    since=None,
    platform="youtube",
    category_id=None,
    cluster_category_id=None
):
    """A cluster is eligible when it: is still an open story (not
    closed/merged), passed clustering review, clears the article/image bar
    from the publisher's config, has no video already in flight or
    published (so this never takes over a cluster a human is already
    working on via the dashboard), isn't excluded (already claimed by
    another pending slot, or already tried and rejected for this slot), and
    -- if `since` is given -- has had real activity on/after that instant.
    Without `since`, a slow news day could resurface a cluster whose last
    article landed days ago just because nothing fresher clears the bar
    yet; callers that only want "today's" news (e.g. the auto-publish
    worker) pass the start of the current calendar day.
    category_id, when given, restricts the search to that one category --
    lets a schedule item claim a topical slot (see worker.py's ensure_slot
    snapshot) instead of every slot competing purely on trend score, where
    a high-volume category (e.g. thoi-su, which sees far more source
    coverage than most others) would otherwise win nearly every slot.
    cluster_category_id restricts to clusters filed under that editorial
    cluster-category (cluster_category_map, e.g. "chinh-sach"), which is
    independent of the automatic category_id above and may hold the
    synthetic cluster of a materialized policy group.
    Omit it (as before) for a slot that should still pick from any
    category. Ranked by trend score, freshest first within that scope."""
    query = {
        "status": {"$in": ["developing", "active"]},
        "clustering.review_required": {"$ne": True},
        "article_count": {"$gte": min_articles},
        # Already folded into a cluster group (pipeline/grouping/) for a
        # long-form video -- its own facts already went into that group's
        # merged fact sheet, so auto-publishing it standalone too would
        # duplicate the same content across two videos.
        "folded_into_group_id": {"$exists": False},
    }
    if category_id:
        query["category_id"] = category_id
    if cluster_category_id:
        filed = db.cluster_category_map.distinct("cluster_id", {"category_id": cluster_category_id})
        if not filed:
            return None
        query["cluster_id"] = {"$in": filed}
    if since is not None:
        query["last_activity_at"] = {"$gte": since}
    if excluded_cluster_ids:
        query["cluster_id"] = {**query.get("cluster_id", {}), "$nin": list(excluded_cluster_ids)}
    # 100, not 50: the auto_publish worker's `since` now spans yesterday +
    # today (see worker.py's _select_and_start), roughly doubling the
    # candidate pool on a normal day. At 50, a real-but-lower-trend-score
    # cluster with plenty of images could get pushed past the cutoff by
    # higher-trend-score clusters that fail the image check below anyway
    # (observed live: a 4-article/12-image cluster ranked #67 by trend
    # score among 76 same-window candidates -- mostly high-trend but
    # image-poor recurring content like lottery results/horoscopes -- so
    # the slot came back with no eligible cluster despite one existing).
    candidates = list(
        db.story_clusters.find(query, {"cluster_id": 1, "is_group": 1, "member_cluster_ids": 1})
        .sort([("trend.score", -1), ("last_activity_at", -1)])
        .limit(100)
    )
    if not candidates:
        return None

    candidate_ids = [c["cluster_id"] for c in candidates]
    has_video_job = set(
        db.cluster_video_jobs.distinct(
            "cluster_id", {"cluster_id": {"$in": candidate_ids}}
        )
    )
    already_publishing = set(
        db.cluster_publications.distinct(
            "cluster_id",
            {
                "cluster_id": {"$in": candidate_ids},
                "platform": str(platform).strip().lower(),
                "status": {"$in": ["reserved", "uploading", "published"]},
            },
        )
    )

    for candidate in candidates:
        cluster_id = candidate["cluster_id"]
        if cluster_id in has_video_job or cluster_id in already_publishing:
            continue
        # A materialized group owns no images itself: its pictures live on
        # its member clusters (same rule as VideoPublishService's image pool).
        image_owners = (
            candidate.get("member_cluster_ids") or [cluster_id]
            if candidate.get("is_group")
            else [cluster_id]
        )
        image_count = db.cluster_images.count_documents(
            {"cluster_id": {"$in": image_owners}, "usage_status": {"$ne": "rejected"}}
        )
        if image_count < min_images:
            continue
        return cluster_id
    return None
