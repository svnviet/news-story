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
    """Each scene's headline as a short bullet (not the full narration --
    that made descriptions very long), an optional CTA line back to
    Tin360's own funnel page (cta_link, built by
    StoryApiServices.build_youtube_cta_link -- see
    docs/youtube-shorts-cta-link.md; omitted entirely if the caller has
    none), and a hashtag footer -- #Shorts so the API upload (unlike an
    in-app recording) reliably classifies as a Short, #tin360 as the fixed
    brand tag, then 2 more drawn from this cluster's own category/keywords
    instead of a static, identical-on-every-video #tintuc. External source
    article links are deliberately left out -- only Tin360's own link
    belongs in the description."""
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
    hashtags = " ".join(
        part
        for part in (
            "#Shorts",
            "#tin360",
            *([_hashtag(category)] if category else []),
            *topic_hashtags,
        )
        if part
    )
    description_lines = [
        line
        for line in (
            bullets,
            f"Đọc chi tiết trên Tin360: {cta_link}" if cta_link else None,
            hashtags,
        )
        if line
    ]
    description = "\n\n".join(description_lines)[
        :4900
    ]  # YouTube's description cap is 5000 chars
    return description, tags
