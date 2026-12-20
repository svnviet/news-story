"""Finds the best eligible cluster for the next auto-publish slot."""

import re
from datetime import datetime, timedelta, timezone

# Words that carry no topic ("bộ", "người", "về"...): two titles sharing only
# these are not about the same thing.
_STOPWORDS = frozenset(
    "của và các những một này khi nói về với cho được trong sau trước đã sẽ đang có không là bị tại từ ra vào "
    "người bộ năm ngày tháng mới lên làm rõ xúc động".split()
)
RECENT_VIDEO_DAYS = 7
MIN_SHARED_TOKENS = 4  # distinct topic words two clusters must share to count as one story


def _topic_tokens(cluster):
    # A group's keywords are the union of its members', so they overlap any
    # recent video on that broad topic; only its own title names the story.
    keywords = [] if cluster.get("is_group") else cluster.get("keywords") or []
    text = " ".join([cluster.get("canonical_title") or "", *keywords]).lower()
    return {t for t in re.findall(r"\w+", text) if len(t) > 1 and t not in _STOPWORDS and not t.isdigit()}


GENERIC_SHARE = 0.08  # a word in more than this share of recent clusters names no story


def generic_tokens(clusters):
    """Words too widespread to identify a story ("tổng", "chủ tịch"...)."""
    counts = {}
    for cluster in clusters:
        for token in _topic_tokens(cluster):
            counts[token] = counts.get(token, 0) + 1
    limit = max(3, GENERIC_SHARE * len(clusters))
    return {token for token, n in counts.items() if n > limit}


def same_story(a, b, generic=frozenset()):
    """Cheap topic test for two clusters. Same-event grouping can miss a
    story that is re-reported from new angles (observed: four clusters on
    one draft law, pairwise scores 0.01-0.33 < the 0.35 grouping bar), so
    the publisher also compares topic words before spending a slot."""
    ta, tb = _topic_tokens(a) - generic, _topic_tokens(b) - generic
    return len(ta & tb) >= MIN_SHARED_TOKENS


def _recent_video_clusters(db, platform, days=RECENT_VIDEO_DAYS):
    """Clusters whose video was published (or is in flight) recently."""
    since = datetime.now(timezone.utc).replace(tzinfo=None) - timedelta(days=days)
    ids = db.cluster_publications.distinct(
        "cluster_id",
        {
            "platform": str(platform).strip().lower(),
            "status": {"$in": ["reserved", "uploading", "published"]},
            "created_at": {"$gte": since},
        },
    )
    if not ids:
        return []
    return list(db.story_clusters.find({"cluster_id": {"$in": ids}}, {"canonical_title": 1, "keywords": 1, "is_group": 1}))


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
    category. Ranked by trend score, freshest first within that scope --
    except under cluster_category_id, where gov-document clusters come first
    (freshest first) and trend only orders the remaining clusters."""
    query = {
        "status": {"$in": ["developing", "active"]},
        "clustering.review_required": {"$ne": True},
        # verification found fewer than FACT_CORE_MIN_MEMBERS members that may
        # contribute facts (e.g. a roundup of unrelated articles)
        "clustering.fact_core_ok": {"$ne": False},
        "article_count": {"$gte": min_articles},
        # Already folded into a cluster group (pipeline/grouping/) for a
        # long-form video -- its own facts already went into that group's
        # merged fact sheet, so auto-publishing it standalone too would
        # duplicate the same content across two videos.
        "folded_into_group_id": {"$exists": False},
        # A gov cluster without enough on-topic facts (policy/gov_clusters.py)
        # is kept but not offered; every other cluster has no such flag.
        "video_ready": {"$ne": False},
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
    projection = {"cluster_id": 1, "is_group": 1, "member_cluster_ids": 1, "canonical_title": 1, "keywords": 1, "origin": 1}
    by_trend = [("trend.score", -1), ("last_activity_at", -1)]
    if cluster_category_id:
        # An editorial category outranks trend: a cluster rooted in a tracked
        # government document (origin "gov", trend score always 0) is the real
        # subject of the category, so it is considered first, freshest document
        # first. Trend only orders the rest. Without this split, 100 trending
        # news clusters filled the candidate window and no document was ever
        # picked.
        gov = list(db.story_clusters.find({**query, "origin": "gov"}, projection).sort(
            [("last_activity_at", -1), ("trend.score", -1)]).limit(100))
        rest = list(db.story_clusters.find({**query, "origin": {"$ne": "gov"}}, projection).sort(by_trend).limit(100))
        candidates = (gov + rest)[:100]
    else:
        candidates = list(db.story_clusters.find(query, projection).sort(by_trend).limit(100))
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

    recent_videos = _recent_video_clusters(db, platform)
    generic = generic_tokens([*recent_videos, *candidates]) if recent_videos else frozenset()
    for candidate in candidates:
        cluster_id = candidate["cluster_id"]
        if cluster_id in has_video_job or cluster_id in already_publishing:
            continue
        # Same story as a video from the last week: skip, otherwise a topic
        # that keeps producing new single-article clusters gets a video each.
        if any(same_story(candidate, done, generic) for done in recent_videos):
            continue
        # A gov-document cluster is rooted in the document, which has no
        # pictures: the video service (vimo-ai) finds them from the script, so
        # the image bar does not apply. Its member RSS images are a bonus.
        if candidate.get("origin") == "gov":
            return cluster_id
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
