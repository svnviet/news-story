"""Description/tags for a cluster's YouTube upload, built from its stored
script/StoryPlan snapshot. Shared by the manual upload route
(api/routes_video.py) and the autonomous publisher
(services/video_publish_service.py) so both produce identical metadata."""

import logging
import re
import unicodedata

log = logging.getLogger("story_api.video_metadata")


def thumbnail_url_for(job: dict) -> str | None:
    """The thumbnail to upload: an editor/service-regenerated one
    (job["thumbnail_override"], see VideoPublishService.regenerate_thumbnail)
    wins over the finished thumbnail vimo-ai produced for this video: the
    thumbnail_image_url on the script snapshot (GET :id/script, vimo-ai
    commit 1770e69). None when vimo-ai didn't return one -- yb-integration
    then simply gets no thumbnail_url and YouTube picks its own frame."""
    override = (job.get("thumbnail_override") or {}).get("thumbnail_url")
    return override or (job.get("script_snapshot") or {}).get("thumbnail_image_url") or None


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


# Channel branding block -- not derived from any per-cluster data. The
# subscribe link follows the channel the video is uploaded to (a "@handle"
# destination); anything else falls back to the main channel's link.
DEFAULT_CHANNEL_HANDLE = "@tin-360-pr"


def channel_blurb(channel_id: str | None = None) -> str:
    handle = (channel_id or "").strip()
    if not handle.startswith("@") or len(handle) < 2 or re.search(r"[\s/]", handle):
        handle = DEFAULT_CHANNEL_HANDLE
    return (
        "📺 Tin360 — kênh cập nhật, tổng hợp tin tức thời sự, chính sách, pháp "
        "luật, kinh tế – xã hội tại Việt Nam.\n"
        f"👉 Đăng ký Tin360 để không bỏ lỡ tin mới: https://www.youtube.com/{handle}"
    )


_CHANNEL_BLURB = channel_blurb()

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


MAX_TITLE_LENGTH = 100
MAX_DESCRIPTION_LENGTH = 5000
# Same safety margin build_youtube_metadata keeps under YouTube's ~500-byte
# combined-tags cap -- see the comment on the tag loop there.
MAX_TAGS_COST = 450


def normalize_seo_overrides(
    title: str | None = None,
    description: str | None = None,
    tags: list[str] | None = None,
) -> dict:
    """An editor's manual SEO edit -> the dict stored as job["seo_overrides"].
    None means "keep the auto-generated value" and is left out entirely, so
    the stored dict only ever holds fields the editor actually set. Raises
    ValueError with a user-facing message for anything YouTube would reject
    at upload time (better here than as an opaque UPLOAD_FAILED later)."""
    overrides: dict = {}
    if title is not None:
        title = title.strip()
        if not title:
            raise ValueError("Title không được để trống")
        if len(title) > MAX_TITLE_LENGTH:
            raise ValueError(f"Title tối đa {MAX_TITLE_LENGTH} ký tự")
        overrides["title"] = title
    if description is not None:
        description = description.strip()
        if len(description) > MAX_DESCRIPTION_LENGTH:
            raise ValueError(f"Description tối đa {MAX_DESCRIPTION_LENGTH} ký tự")
        overrides["description"] = description
    if tags is not None:
        cleaned, seen, total_cost = [], set(), 0
        for tag in tags:
            tag = tag.strip()
            key = tag.casefold()
            if not tag or key in seen:
                continue
            total_cost += _tag_join_cost(tag)
            seen.add(key)
            cleaned.append(tag)
        if total_cost > MAX_TAGS_COST:
            raise ValueError(
                f"Tags vượt giới hạn của YouTube ({total_cost}/{MAX_TAGS_COST} byte)"
            )
        overrides["tags"] = cleaned
    return overrides


def apply_seo_overrides(
    title: str, description: str, tags: list[str], overrides: dict | None
) -> tuple[str, str, list[str]]:
    overrides = overrides or {}
    return (
        overrides.get("title", title),
        overrides.get("description", description),
        overrides.get("tags", tags),
    )


_MAX_BASE_TAGS = 6  # 8 tags in all: the last slots are for unaccented twins
_MIN_TAGS_BEFORE_ARTICLE = 3  # article keywords only top the list up to this many
_MAX_TAGS = 8
_MAX_TAG_LENGTH = 30
_MAX_TOPIC_HASHTAGS = 3  # the first 3 hashtags are the ones YouTube shows above the title
_MAX_HASHTAG_LENGTH = 25
_MAX_DESCRIPTION_LENGTH = 4900  # YouTube's cap is 5000


def _unaccent(text: str) -> str:
    """"Đào Hồng Lan" -> "Dao Hong Lan", the spelling people type without a
    Vietnamese keyboard. đ/Đ have no Unicode decomposition, so they are
    mapped by hand."""
    decomposed = unicodedata.normalize("NFD", text.replace("đ", "d").replace("Đ", "D"))
    return "".join(ch for ch in decomposed if not unicodedata.combining(ch))


def _is_english_filler(tag: str) -> bool:
    """A lowercase, accent-free, digit-free scene keyword ("rain", "meter",
    "ha-noi") is vimo-ai's visual-search vocabulary, not a topic a Vietnamese
    viewer searches for. Anything with an accent, a capital or a digit
    (Agribank, USD, 2030) is kept."""
    return tag.isascii() and tag == tag.lower() and not any(ch.isdigit() for ch in tag)


def _is_acronym(text: str) -> bool:
    return text.isascii() and text.isalpha() and text.isupper() and 2 <= len(text) <= 6


# Common nouns the extractor mislabels as organizations.
_GENERIC_ENTITIES = {
    "cơ quan", "cơ quan chức năng", "lực lượng chức năng", "chính quyền",
    "người dân", "nhà chức trách", "đơn vị", "doanh nghiệp",
}


def _entity_tags(entities: dict | None) -> list[str]:
    """The cluster's named entities (people, organizations, locations --
    ClusterService fills these from the article titles) as tag candidates.
    The extractor also emits bare generic words ("Tòa", "Cơ quan", "Đảng") as
    organizations/people, so a person or organization must be two or more
    words or an acronym (UBND, TAND); a location may be a single word."""
    entities = entities or {}
    tags: list[str] = []
    for kind in ("people", "organizations", "locations"):
        for name in entities.get(kind) or []:
            name = (name or "").strip()
            if kind == "locations":
                ok = len(name) >= 3
            else:
                ok = len(name.split()) >= 2 or _is_acronym(name)
            if ok and name.split()[-1].casefold() in _FRAGMENT_EDGE_WORDS | {"tp"}:
                ok = False  # cut mid-phrase ("Công an TP")
            if ok and name.casefold() not in _GENERIC_ENTITIES and name not in tags:
                tags.append(name)
    # The extractor sometimes glues the next capitalised word onto a name
    # ("Bệnh viện Bạch Mai Tài"): when a shorter entity is a word-prefix of a
    # longer one, keep the shorter.
    return [
        name
        for name in tags
        if not any(name.startswith(other + " ") for other in tags if other != name)
    ]


# Words a real phrase never starts or ends with: a keyword cut around one of
# them ("Ở Ninh", "Tại Lâm", "Gần 1", "Lớn Vận Động") is a tokenizer n-gram
# fragment, not a phrase.
_FRAGMENT_EDGE_WORDS = {
    "ở", "tại", "của", "và", "với", "trong", "gần", "về", "cho", "từ", "đến",
    "là", "có", "được", "các", "những", "một", "sau", "trước", "khi", "để",
    "bị", "đã", "sẽ", "vụ", "càng", "rất", "đang", "như", "theo", "trên", "dưới",
}


def _is_usable_article_keyword(tag: str) -> bool:
    """cluster["keywords"] is title_enriched.important_tokens: Title Case
    n-grams cut at arbitrary points. Only whole-looking multi-word phrases
    pass: two or more words, no function word or bare number at either edge."""
    words = tag.split()
    if len(words) < 2:
        return False
    for edge in (words[0], words[-1]):
        if edge.casefold() in _FRAGMENT_EDGE_WORDS or edge.isdigit():
            return False
    return True


def _select_tags(candidates: list[tuple[str, str]]) -> tuple[list[str], list[str]]:
    """candidates: (tag, source) in priority order, source one of "entity",
    "scene" (vimo-ai's visual keywords), "trend", "article". Returns
    (tags, hashtag_tags).

    Up to 6 distinct tags of at most 30 chars -- a longer one is skipped, not
    cut, since cutting a joined multi-phrase keyword mid-word made a junk tag
    -- then an unaccented twin for each of the first two accented tags, all
    inside the 450-byte combined cap (MAX_TAGS_COST). "article" keywords are
    only a fallback to reach _MIN_TAGS_BEFORE_ARTICLE tags and are never used
    as hashtags, which are far more visible than tags."""
    tags: list[str] = []
    hashtag_tags: list[str] = []
    seen: set[str] = set()
    total_cost = 0

    def add(tag: str) -> bool:
        nonlocal total_cost
        cost = _tag_join_cost(tag)
        if total_cost + cost > MAX_TAGS_COST:
            return False
        total_cost += cost
        seen.add(tag.casefold())
        tags.append(tag)
        return True

    for tag, source in candidates:
        tag = tag.strip()
        if not tag or len(tag) > _MAX_TAG_LENGTH or tag.casefold() in seen:
            continue
        if source == "scene" and _is_english_filler(tag):
            continue
        if source == "article" and (
            len(tags) >= _MIN_TAGS_BEFORE_ARTICLE or not _is_usable_article_keyword(tag)
        ):
            continue
        if not add(tag):
            break
        if source != "article":
            hashtag_tags.append(tag)
        if len(tags) >= _MAX_BASE_TAGS:
            break
    for tag in list(hashtag_tags[:2]):
        plain = _unaccent(tag)
        if plain.casefold() not in seen and len(tags) < _MAX_TAGS:
            add(plain)
    return tags, hashtag_tags


def build_facebook_caption(
    job: dict, cta_link: str | None = None, entities: dict | None = None
) -> str:
    """Reel caption. Facebook has no tags, so hashtags go in the text; none of
    the YouTube blurb (channel link, chapters, #Shorts) belongs here."""
    snapshot = job.get("script_snapshot") or {}
    headlines = [s["headline"].strip() for s in snapshot.get("scenes") or [] if s.get("headline")]
    _, hashtag_tags = _select_tags([(name, "entity") for name in _entity_tags(entities)])
    hashtags = ["#" + "".join(tag.split()) for tag in hashtag_tags[:_MAX_TOPIC_HASHTAGS]]
    blocks = [
        snapshot.get("video_title") or "",
        "\n".join(f"• {headline}" for headline in headlines),
        f"Chi tiết: {cta_link}" if cta_link else "",
        " ".join([*hashtags, "#Tin360"]),
    ]
    return "\n\n".join(block for block in blocks if block)[:2200]


def build_youtube_metadata(
    job: dict,
    cta_link: str | None = None,
    article_keywords: list[str] | None = None,
    trend_keywords: list[str] | None = None,
    entities: dict | None = None,
    channel_id: str | None = None,
) -> tuple[str, list[str]]:
    """Description and tags for a cluster's YouTube upload. channel_id (the
    destination "@handle") picks the subscribe link in the channel blurb.

    Description, in order: the video's topic line (vimo-ai's video_title, or
    the first scene's headline) as the opening line -- the search-relevant
    phrase goes first, the brand lives in the footer; each scene's headline as
    a short bullet; a generic engagement line; an optional CTA line back to
    Tin360's own funnel page (cta_link, see docs/youtube-shorts-cta-link.md;
    omitted if the caller has none); hashtags; estimated chapters
    (_build_timestamps; long-news only in practice); the fixed channel blurb
    and copyright/sourcing disclaimer. External source article links are
    deliberately left out -- only Tin360's own link belongs here.

    Hashtags: YouTube shows the first three above the title, so the video's
    own main topics (drawn from its tags) come first, then the fixed #tin360
    brand tag, then #Shorts -- only for an actual vertical/square render
    (job["story_plan_preview"]["resolution"] missing, as short-news leaves
    it, or height >= width). Tagging a landscape long-news/extended-news
    upload #Shorts got it auto-classified (and algorithmically distributed)
    as a Short despite being minutes long -- confirmed live 2026-10-04.

    Tags (_select_tags), in priority order: the cluster's named entities
    (people/organizations/locations), vimo-ai's scene keywords minus its
    English search filler, Google Trends keywords, and -- only to reach 3
    tags -- whole-looking phrases from the article keywords (raw title
    n-grams, never hashtags). The category slug ("thoi-su") is neither a tag
    nor a hashtag: it is a site taxonomy label, not something viewers
    search for.

    If the 4900-char cap is exceeded the chapter list goes first, then
    bullets from the end -- the blurb and disclaimer are never cut."""
    scenes = ((job.get("script_snapshot") or {}).get("scenes")) or []

    scene_keywords: list[str] = []
    for scene in scenes:
        for keyword in (scene.get("visual_intent") or {}).get("keywords") or []:
            if keyword not in scene_keywords:
                scene_keywords.append(keyword)
    tags, hashtag_tags = _select_tags(
        [(name, "entity") for name in _entity_tags(entities)]
        + [(keyword, "scene") for keyword in scene_keywords]
        + [(keyword, "trend") for keyword in (trend_keywords or [])]
        + [(keyword, "article") for keyword in (article_keywords or [])]
    )

    headlines = [
        scene["headline"].strip()
        for scene in scenes
        if scene.get("headline", "").strip()
    ]
    topic_hashtags, seen_hashtags = [], set()
    for tag in hashtag_tags:
        hashtag = _hashtag(tag)
        key = _unaccent(hashtag).casefold()
        if len(hashtag) <= _MAX_HASHTAG_LENGTH and key not in seen_hashtags:
            seen_hashtags.add(key)
            topic_hashtags.append(hashtag)
    resolution = (job.get("story_plan_preview") or {}).get("resolution") or {}
    width, height = resolution.get("width"), resolution.get("height")
    # short-news (and any other template that doesn't set a resolution
    # block) falls back to vimo-ai's own vertical default -- #Shorts stays
    # correct there. long-news/extended-news explicitly request a landscape
    # 1920x1080 frame; YouTube's own Shorts eligibility is vertical/square
    # (height >= width), so only tag #Shorts when that holds.
    is_vertical_or_unset = not (width and height) or height >= width
    hashtags = " ".join(
        [*topic_hashtags[:_MAX_TOPIC_HASHTAGS], "#tin360"]
        + (["#Shorts"] if is_vertical_or_unset else [])
    )
    intro_topic = (job.get("script_snapshot") or {}).get("video_title") or (
        headlines[0] if headlines else None
    )
    timestamps = _build_timestamps(scenes)

    def render(bullets: list[str], with_timestamps: bool) -> str:
        blocks = [
            intro_topic,
            "\n".join(f"• {headline}" for headline in bullets),
            "📌 Theo dõi đến cuối video để nắm đầy đủ thông tin quan trọng nhất."
            if bullets
            else None,
            f"Đọc chi tiết trên Tin360: {cta_link}" if cta_link else None,
            hashtags,
            timestamps if with_timestamps else None,
            channel_blurb(channel_id),
            _DISCLAIMER,
        ]
        return "\n\n".join(block for block in blocks if block)

    bullets = list(headlines)
    description = render(bullets, True)
    if len(description) > _MAX_DESCRIPTION_LENGTH:
        description = render(bullets, False)
    while len(description) > _MAX_DESCRIPTION_LENGTH and len(bullets) > 1:
        bullets.pop()
        description = render(bullets, False)
    return description[:_MAX_DESCRIPTION_LENGTH], tags
