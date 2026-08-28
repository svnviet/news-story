"""Description/tags for a cluster's YouTube upload, built from its stored
script/StoryPlan snapshot. Shared by the manual upload route
(api/routes_video.py) and the autonomous publisher
(services/video_publish_service.py) so both produce identical metadata."""

import re


def _hashtag(text: str) -> str:
    """A tag/category string -> a single hashtag token: strip whitespace and
    hyphens (category slugs are hyphenated, e.g. "phap-luat"), no spaces
    left since a space would end the hashtag early on YouTube."""
    return "#" + re.sub(r"[\s-]+", "", text.strip())


def build_youtube_metadata(job: dict, cta_link: str | None = None) -> tuple[str, list[str]]:
    """Each scene's headline as a short bullet (not the full narration --
    that made descriptions very long), each source article as its own link
    line (YouTube auto-linkifies bare URLs), an optional CTA line back to
    Tin360's own funnel page (cta_link, built by
    StoryApiServices.build_youtube_cta_link -- see
    docs/youtube-shorts-cta-link.md; omitted entirely if the caller has
    none), and a hashtag footer -- #Shorts so the API upload (unlike an
    in-app recording) reliably classifies as a Short, #tin360 as the fixed
    brand tag, then 2 more drawn from this cluster's own category/keywords
    instead of a static, identical-on-every-video #tintuc."""
    story_plan = ((job.get("story_plan_preview") or {}).get("story_plan")) or {}
    scenes = ((job.get("script_snapshot") or {}).get("scenes")) or []

    keywords: list[str] = []
    for scene in scenes:
        for keyword in (scene.get("visual_intent") or {}).get("keywords") or []:
            if keyword not in keywords:
                keywords.append(keyword)
    category = story_plan.get("category")
    candidate_tags = ([category] if category else []) + keywords

    tags, seen, total_length = [], set(), 0
    for tag in candidate_tags:
        tag = tag.strip()[:30]
        key = tag.casefold()
        if not tag or key in seen:
            continue
        total_length += len(tag) + 1  # YouTube caps combined tag length around 500 chars
        if total_length > 450:
            break
        seen.add(key)
        tags.append(tag)

    headlines = [scene["headline"].strip() for scene in scenes if scene.get("headline", "").strip()]
    bullets = "\n".join(f"• {headline}" for headline in headlines)
    source_urls = [source["article_url"] for source in story_plan.get("sources") or [] if source.get("article_url")]
    topic_hashtags = [_hashtag(tag) for tag in tags if tag != category][:2]
    hashtags = " ".join(part for part in ("#Shorts", "#tin360", *([_hashtag(category)] if category else []), *topic_hashtags) if part)
    description_lines = [line for line in (
        bullets,
        "Nguồn:\n" + "\n".join(source_urls) if source_urls else None,
        f"Đọc chi tiết trên Tin360: {cta_link}" if cta_link else None,
        hashtags,
    ) if line]
    description = "\n\n".join(description_lines)[:4900]  # YouTube's description cap is 5000 chars
    return description, tags
