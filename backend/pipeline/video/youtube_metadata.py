"""Description/tags for a cluster's YouTube upload, built from its stored
script/StoryPlan snapshot. Shared by the manual upload route
(api/routes_video.py) and the autonomous publisher
(services/video_publish_service.py) so both produce identical metadata."""

import logging
import re

log = logging.getLogger("story_api.video_metadata")


def thumbnail_url_for(job: dict) -> str | None:
    """The finished thumbnail vimo-ai produced for this video: the
    thumbnail_image_url on the script snapshot (GET :id/script, vimo-ai
    commit 1770e69). None when vimo-ai didn't return one -- yb-integration
    then simply gets no thumbnail_url and YouTube picks its own frame."""
    return (job.get("script_snapshot") or {}).get("thumbnail_image_url") or None


def refresh_thumbnail_from_script(
    vimo_client, jobs, cluster_id, project_id, video_generation_id
) -> None:
    """Vimo-ai only fills in thumbnail_text/thumbnail_image_id/
    thumbnail_image_url on GET :id/script once TIMELINE_ASSEMBLY (which runs
    after TTS) has picked the image's real dimensions -- confirmed with
    vimo-ai 2026-09-27. The one and only get_script() call in the poll loop
    (worker.py::_check_generation / video_publish_service.py::_run_poll)
    happens at SCRIPT_READY/MEDIA_READY, before rendering even starts, so
    those fields were usually still null in the stored script_snapshot from
    then on -- nothing re-read the script afterward. Call this once more at
    COMPLETED, when TIMELINE_ASSEMBLY is guaranteed to have already run, to
    pick up whatever arrived late.

    Best-effort and silent on failure: a 404 (a render-assemble retry's
    project id was never the one SCRIPT_GENERATION ran on, see
    video_publish_service.py's own get_generated_script docstring) or a
    script that still has every thumbnail field null just leaves the
    earlier snapshot as the best available answer -- never worth failing
    the whole COMPLETED transition over."""
    try:
        script = vimo_client.get_script(project_id)
    except Exception:
        log.warning(
            "refresh_thumbnail_from_script: get_script failed for cluster=%s "
            "project=%s -- keeping the earlier snapshot",
            cluster_id,
            project_id,
            exc_info=True,
        )
        return
    if not script:
        return
    if not any(
        script.get(field)
        for field in ("thumbnail_text", "thumbnail_image_id", "thumbnail_image_url")
    ):
        return  # nothing new -- don't clobber a populated snapshot with an all-null one
    jobs.record_script(cluster_id, script, video_generation_id)


def merge_scene_timing(jobs, cluster_id, video_generation_id, script_snapshot, output):
    """Merges vimo-ai's real per-scene timing (output["scenes"], from
    GET :id/output -- already offset for the final rendered video, e.g. +2s
    if a thumbnail lead-in frame was inserted) into the stored
    script_snapshot's own scenes, keyed by scene_id. Supersedes the earlier
    GET :id/audio endpoint per vimo-ai's own guidance (2026-10): same kind
    of data, already the right source for sync, and no second API call --
    output is already fetched at this same point for mark_video_ready.
    Best-effort: if output has no "scenes" field yet (older vimo-ai build,
    or genuinely not available), leaves the snapshot untouched --
    _build_timestamps falls back to target_duration_seconds-based estimates
    for any scene missing real timing."""
    timing_by_scene = {
        scene["scene_id"]: (scene.get("start_ms"), scene.get("end_ms"))
        for scene in (output.get("scenes") or [])
        if scene.get("scene_id")
    }
    if not timing_by_scene or not script_snapshot:
        return
    scenes = script_snapshot.get("scenes") or []
    changed = False
    for scene in scenes:
        timing = timing_by_scene.get(scene.get("scene_id"))
        if timing and (scene.get("start_ms"), scene.get("end_ms")) != timing:
            scene["start_ms"], scene["end_ms"] = timing
            changed = True
    if changed:
        jobs.record_script(cluster_id, script_snapshot, video_generation_id)


def video_title_for(cluster: dict, job: dict) -> str:
    """The YouTube upload title: vimo-ai's own SEO-optimized video_title on
    the script snapshot when present (proper noun/location first, "[event]
    + [angle/consequence]" structure -- observed live 2026-09-23), else the
    cluster's raw source-article headline (canonical_title) as before.
    Truncated to YouTube's title limit either way."""
    title = (job.get("script_snapshot") or {}).get("video_title") or cluster.get(
        "canonical_title"
    )
    return (title or "Untitled")[:100]


# Fixed channel branding -- same block on every video, not derived from any
# per-cluster data. Keep in sync with the real channel handle if it ever
# changes; nothing reads this from config today.
_CHANNEL_BLURB = (
    "📺 Tin360 — kênh cập nhật, tổng hợp tin tức thời sự, chính sách, pháp "
    "luật, kinh tế – xã hội tại Việt Nam.\n"
    "👉 Đăng ký Tin360 để không bỏ lỡ tin mới: https://www.youtube.com/@tin-360-pr"
)

# Deliberately does not claim a specific image source (stock library vs.
# source-article photo) -- vimo-ai's IMAGE_ACQUISITION mixes both depending
# on what it finds (see ImageCandidate.provider/license_status), so a single
# fixed claim would sometimes be false. Also does not claim "fair use" of
# any clip/footage -- this pipeline never reuses video footage at all, only
# AI narration over still images, so there's nothing to invoke fair use for.
_DISCLAIMER = (
    "📚 Nguồn thông tin: tổng hợp từ báo chí chính thống và văn bản pháp "
    "luật công khai. Nội dung phục vụ mục đích cập nhật – tổng hợp, không "
    "thay thế văn bản/bài viết gốc.\n"
    "🖼️ Hình ảnh minh họa: từ nguồn báo chí công khai và thư viện ảnh hợp "
    "pháp.\n"
    "🎙️ Giọng đọc và dựng video: thực hiện bằng công nghệ AI.\n"
    "📢 Kênh không đại diện cho bất kỳ tổ chức, cơ quan nào. Nội dung mang "
    "tính tổng hợp, luôn tuân thủ pháp luật Việt Nam và chính sách YouTube."
)


def _format_timestamp(seconds: float) -> str:
    minutes, secs = divmod(int(seconds), 60)
    return f"{minutes}:{secs:02d}"


# YouTube only turns a description's "0:00 Label" lines into clickable
# chapters once each one spans at least ~10s -- a marker under that just
# never becomes clickable, so there's no point emitting one.
_MIN_CHAPTER_SECONDS = 10


def _build_timestamps(scenes: list[dict]) -> str | None:
    """YouTube turns a description's own "0:00 Label" lines into clickable
    chapters once there are >=3 of them, each at least ~10s apart, and the
    first one is exactly 0:00. Per-scene timing prefers vimo-ai's real
    start_ms/end_ms (GET :id/output's scenes[], merged in by
    merge_scene_timing -- already offset for the final rendered video) over
    the Editorial Plan's *planned* target_duration_seconds (script_planner.py),
    which can drift from the actual TTS-paced rendering; falls back to the
    estimate for any scene missing real timing (not yet merged, or an older
    vimo-ai build).

    Consecutive scenes are merged into one marker until the accumulated span
    clears _MIN_CHAPTER_SECONDS, rather than emitting one marker per scene --
    a short scene's content isn't lost (it's still in the bullet list above),
    it just doesn't start its own timestamp. The merged list's first marker
    always displays 0:00 (YouTube's hard requirement), even though the real
    first scene can start a couple seconds in (a thumbnail lead-in frame).
    For a short-news video (15-30s total, scenes only a few seconds each)
    this almost always merges down to under 3 markers and the whole block is
    omitted -- there's rarely enough runtime for a short video to earn even
    one real chapter, let alone three."""
    entries = []  # (start_seconds, end_seconds, headline), chronological
    elapsed = 0.0
    for scene in scenes:
        headline = (scene.get("headline") or "").strip()
        start_ms, end_ms = scene.get("start_ms"), scene.get("end_ms")
        if start_ms is not None and end_ms is not None:
            start, end = start_ms / 1000, end_ms / 1000
        else:
            duration = scene.get("target_duration_seconds") or 0
            start, end = elapsed, elapsed + duration
        elapsed = end
        if headline:
            entries.append((start, end, headline))
    if not entries:
        return None

    chapters = []  # (display_start_seconds, headline)
    chapter_start = 0.0  # first marker is always 0:00, see docstring
    chapter_headline = entries[0][2]
    span_end = entries[0][1]
    for start, end, headline in entries[1:]:
        if span_end - chapter_start >= _MIN_CHAPTER_SECONDS:
            chapters.append((chapter_start, chapter_headline))
            chapter_start, chapter_headline = start, headline
        span_end = end
    chapters.append((chapter_start, chapter_headline))

    if len(chapters) < 3:
        return None
    return "\n".join(f"{_format_timestamp(t)} {h}" for t, h in chapters)


def _hashtag(text: str) -> str:
    """A tag/category string -> a single hashtag token: strip whitespace and
    hyphens (category slugs are hyphenated, e.g. "phap-luat"), no spaces
    left since a space would end the hashtag early on YouTube."""
    return "#" + re.sub(r"[\s-]+", "", text.strip())


def _tag_join_cost(tag: str) -> int:
    """Bytes this tag adds to YouTube's ~500-byte combined-tags cap: the
    tag's own UTF-8 length (diacritics are 2-3 bytes each -- a plain
    len(tag) badly undercounts Vietnamese text), +2 for the quotes YouTube
    wraps around any tag containing whitespace when it comma-joins the
    tags property (a bare space would otherwise read as a delimiter
    between two tags), +1 for that joining comma itself."""
    quoted = 2 if any(ch.isspace() for ch in tag) else 0
    return len(tag.encode("utf-8")) + quoted + 1


def build_youtube_metadata(
    job: dict,
    cta_link: str | None = None,
    article_keywords: list[str] | None = None,
    trend_keywords: list[str] | None = None,
) -> tuple[str, list[str]]:
    """A one-line topical intro (vimo-ai's video_title, or the first scene's
    headline as a fallback), each scene's headline as a short bullet (not
    the full narration -- that made descriptions very long), a generic
    engagement line, an optional CTA line back to Tin360's own funnel page
    (cta_link, built by StoryApiServices.build_youtube_cta_link -- see
    docs/youtube-shorts-cta-link.md; omitted entirely if the caller has
    none), a hashtag footer -- #Shorts only for an actual vertical/square
    render (job["story_plan_preview"]["resolution"] missing, as short-news
    leaves it, or height >= width) so the API upload reliably classifies as
    a Short, since tagging a landscape long-news/extended-news upload
    #Shorts got it auto-classified (and algorithmically distributed) as a
    Short despite being minutes long -- confirmed live on a long-news
    upload, 2026-10-04. #tin360 as the fixed brand tag, then 2 more drawn
    from this cluster's own category/keywords instead of a static,
    identical-on-every-video #tintuc -- then an
    estimated chapter/timestamp list (_build_timestamps; long-news only in
    practice, see its own docstring), the fixed channel blurb, and the fixed
    copyright/sourcing disclaimer. External source article links are
    deliberately left out of all of this -- only Tin360's own link belongs
    in the description. Ordered so that if the 5000-char cap truncates
    anything, it's the boilerplate tail (timestamps/blurb/disclaimer) that
    goes missing, never the intro/bullets/CTA/hashtags."""
    story_plan = ((job.get("story_plan_preview") or {}).get("story_plan")) or {}
    scenes = ((job.get("script_snapshot") or {}).get("scenes")) or []

    keywords: list[str] = []
    for scene in scenes:
        for keyword in (scene.get("visual_intent") or {}).get("keywords") or []:
            if keyword not in keywords:
                keywords.append(keyword)
    category = story_plan.get("category")
    # Trend keywords are appended after editorial/script keywords so they
    # enrich every upload platform without displacing the reviewed metadata.
    candidate_tags = (
        ([category] if category else [])
        + keywords
        + list(article_keywords or [])
        + list(trend_keywords or [])
    )

    tags, seen, total_length = [], set(), 0
    for tag in candidate_tags:
        tag = tag.strip()[:30]
        key = tag.casefold()
        if not tag or key in seen:
            continue
        # YouTube caps the combined, comma-joined tags property around 500
        # bytes (it rejects the whole upload with a generic "invalid video
        # keywords" error past that, no per-tag signal) -- a tag set this
        # code once measured as comfortably under 450 *characters* came out
        # to 643 real quoted-join bytes and got every upload for that
        # cluster permanently rejected (see cluster 2e9b85ed, job 176,
        # 2026-09-15). 450 stays a safety margin under the real ~500 cap.
        total_length += _tag_join_cost(tag)
        if total_length > 450:
            break
        seen.add(key)
        tags.append(tag)

    headlines = [
        scene["headline"].strip()
        for scene in scenes
        if scene.get("headline", "").strip()
    ]
    bullets = "\n".join(f"• {headline}" for headline in headlines)
    topic_hashtags = [_hashtag(tag) for tag in tags if tag != category][:2]
    resolution = (job.get("story_plan_preview") or {}).get("resolution") or {}
    width, height = resolution.get("width"), resolution.get("height")
    # short-news (and any other template that doesn't set a resolution
    # block) falls back to vimo-ai's own vertical default -- #Shorts stays
    # correct there. long-news/extended-news explicitly request a landscape
    # 1920x1080 frame; YouTube's own Shorts eligibility is vertical/square
    # (height >= width), so only tag #Shorts when that holds.
    is_vertical_or_unset = not (width and height) or height >= width
    hashtags = " ".join(
        part
        for part in (
            "#Shorts" if is_vertical_or_unset else None,
            "#tin360",
            *([_hashtag(category)] if category else []),
            *topic_hashtags,
        )
        if part
    )
    intro_topic = (job.get("script_snapshot") or {}).get("video_title") or (
        headlines[0] if headlines else None
    )
    description_lines = [
        line
        for line in (
            f"📰 Tin360 cập nhật: {intro_topic}." if intro_topic else None,
            bullets,
            "📌 Theo dõi đến cuối video để nắm đầy đủ thông tin quan trọng nhất."
            if bullets
            else None,
            f"Đọc chi tiết trên Tin360: {cta_link}" if cta_link else None,
            hashtags,
            _build_timestamps(scenes),
            _CHANNEL_BLURB,
            _DISCLAIMER,
        )
        if line
    ]
    description = "\n\n".join(description_lines)[
        :4900
    ]  # YouTube's description cap is 5000 chars
    return description, tags
