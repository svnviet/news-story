"""Losslessly adapt an Editorial Plan to vimo-ai's StoryPlan contract.

The Editorial Plan owns every content decision: selection, wording, order,
certainty, provenance, and duration.  This module only changes the JSON shape.
It must never rewrite, truncate, re-rank, or invent editorial content.
"""

from repositories.source_item_repository import mongo_id

# Was 140 since before this constant had any comment, then 180 (vimo-ai's
# confirmed hard server-side ceiling as of 2026-10-20 -- see
# clients/dto/vimo.py::EditorialProfile.target_wpm). Two independent
# real-render measurements agreed vimo-ai's actual TTS reads far faster than
# either of those: 2026-10-05 (project cmutmdt5q00kduikkmr6gjwpm, voice
# vi-VN-Wavenet-A) measured ~288 WPM (see
# pipeline/scripting/script_planner.py::VIMO_SPEAKING_RATE_CORRECTION's own
# comment); 2026-10-20 (cluster 2cf57387-..., narrative_template/extended-news
# generation) independently measured ~269 WPM the same way. vimo-ai has
# since raised the target_wpm ceiling (2026-10-20) specifically so this can
# be set close to that real pace instead of forcing the mismatch to be
# absorbed indirectly via target_duration_seconds/compression_factor. 300
# sits inside vimo-ai's stated new 300-330 range and close to the real
# measured 269-288 WPM; re-tune from real renders once a few land at this
# value -- extended-news.yaml's duration.compression_factor no longer needs
# to overcorrect for the old wpm shortfall now that this is fixed.
TARGET_WPM = 300

_CERTAINTY_TO_STORY_PLAN = {
    "corroborated": "confirmed",
    "single_source": "probable",
    "attributed": "probable",
    "disputed": "uncertain",
    "uncertain": "uncertain",
}


def _selected_items(plan):
    """Yield selected items once, in the exact order chosen by the planner.

    ``hook`` is a presentation instruction which mirrors ``main_event`` and
    is therefore not a second fact. Closing can likewise point at an already
    selected uncertainty; identical fact IDs are emitted once. A reused ID
    with different wording is rejected instead of silently changing content.
    """
    seen = {}
    for section in plan.get("sections") or []:
        section_name = section.get("section")
        if section_name == "hook":
            continue
        for index, item in enumerate(section.get("items") or [], start=1):
            statement = item.get("sentence_raw")
            if not statement:
                continue
            fact_id = item.get("fact_id") or f"{section_name}_{index:02d}"
            if fact_id in seen:
                if seen[fact_id] != statement:
                    raise ValueError(
                        f"Editorial Plan reuses fact_id {fact_id!r} with different text"
                    )
                continue
            seen[fact_id] = statement
            yield fact_id, item


def _hook_instruction(plan):
    for section in plan.get("sections") or []:
        if section.get("section") == "hook":
            return section.get("instruction") or None
    return None


def _build_sources(db, source_ids, headline):
    converted_ids = [mongo_id(source_id) for source_id in source_ids]
    source_documents = {
        str(document["_id"]): document
        for document in db.source_items.find({"_id": {"$in": converted_ids}})
    }
    images_by_source = {source_id: [] for source_id in source_ids}
    if converted_ids:
        images = db.cluster_images.find(
            {"source_item_id": {"$in": converted_ids}}
        ).sort("position", 1)
        for image in images:
            source_id = str(image.get("source_item_id"))
            image_url = image.get("image_url")
            if source_id in images_by_source and image_url:
                images_by_source[source_id].append(image_url)

    # Missing source metadata must not cause provenance to be replaced by the
    # cluster ID. Keep the real citation ID and provide schema-safe metadata;
    # this makes the missing record visible without corrupting attribution.
    return [
        {
            "source_id": source_id,
            "article_url": (source_documents.get(source_id) or {}).get("canonical_url")
            or "https://example.com",
            "title": (source_documents.get(source_id) or {}).get("title_raw")
            or headline,
            "image_urls": images_by_source[source_id],
        }
        for source_id in source_ids
    ]


def build_story_plan(db, cluster, plan, manual_image_urls=None):
    """Convert an existing Editorial Plan without making content decisions.

    manual_image_urls: an editor's saved per-scene picks from the "Tạo
    video chi tiết" review page (ImageMapping.tsx), in scene order --
    ClusterImageSelectionRepository. When given, prepended as a synthetic,
    uncited source so vimo-ai's IMAGE_ACQUISITION stage sees them first in
    its round-robin "provided images" pool (video-pipeline.service.ts:
    `providedImageUrls[index % providedImageUrls.length]`) instead of
    falling through to a fresh Google/free image search. This is a
    best-effort nudge, not a guaranteed scene_id assignment -- vimo-ai has
    no scene-keyed image override today, and scene identity itself isn't
    stable across a regeneration (a fresh script can reorder/change scene
    count), so "scene N's pick lands back on scene N" is not promised."""
    if not plan:
        raise ValueError("Editorial Plan is required before building a Vimo StoryPlan")

    headline = cluster.get("canonical_title") or ""
    if not headline:
        raise ValueError("Cluster headline is required")
    if len(headline) > 160:
        raise ValueError("Cluster headline exceeds Vimo's 160-character limit")

    facts = []
    all_source_ids = []
    for fact_id, item in _selected_items(plan):
        source_ids = list(
            dict.fromkeys(str(source_id) for source_id in item.get("source_ids") or [])
        )
        facts.append(
            {
                "fact_id": str(fact_id),
                # Deliberately verbatim: Step 6.1 is not another writer.
                "statement": item["sentence_raw"],
                "source_ids": source_ids,
                "certainty": _CERTAINTY_TO_STORY_PLAN.get(
                    item.get("certainty"), "uncertain"
                ),
            }
        )
        for source_id in source_ids:
            if source_id not in all_source_ids:
                all_source_ids.append(source_id)

    if not facts:
        raise ValueError("Editorial Plan contains no selected facts")

    duration = plan.get("duration") or {}
    target_duration = duration.get("recommended_seconds")
    if target_duration is None:
        target_duration = duration.get("preferred_seconds")
    if target_duration is None:
        raise ValueError("Editorial Plan target duration is required")

    story_plan = {
        "story_plan_id": cluster["cluster_id"],
        # The Fact Sheet revision is the stable content revision from
        # which this Editorial Plan was generated.
        "story_plan_version": int(plan.get("fact_sheet_revision") or 1),
        "language": "vi-VN",
        "category": cluster.get("category_id") or plan.get("category_id") or "general",
        "event_type": "story-cluster",
        "headline": headline,
        "target_duration_seconds": target_duration,
        "facts": facts,
        "sources": _build_sources(db, all_source_ids, headline),
        "editorial_profile": {
            "tone": "neutral",
            "style": "television_news",
            "sentence_style": "short",
            "target_wpm": TARGET_WPM,
            # Per-template, carried through from ScriptPlanner.build()'s
            # output (see its own "article_type" key) -- None for any
            # template that doesn't set one, which clients/dto/vimo.py's
            # EditorialProfile.article_type + exclude_none=True then drops
            # from the outbound request entirely instead of sending null.
            "article_type": plan.get("article_type"),
        },
    }
    hook_instruction = _hook_instruction(plan)
    if hook_instruction:
        story_plan["hook"] = {"instruction": hook_instruction}

    # Opt-in, same discipline as "hook"/"article_type" above -- only a
    # qa_blocks template (see ScriptPlanner._build_narrative_template)
    # sets this; every other template leaves plan["narrative_template"]
    # unset, and vimo-ai's existing flat "one scene per fact" behavior is
    # unchanged when the key is absent (see
    # docs/vimo-ai-integration-notes.md).
    narrative_template = plan.get("narrative_template")
    if narrative_template:
        story_plan["narrative_template"] = narrative_template

    if manual_image_urls:
        # Not cited by any fact (source_ids never reference it) -- vimo-ai's
        # StoryPlan schema only requires every fact.source_ids entry to
        # resolve to a real sources[].source_id, it doesn't forbid an extra,
        # uncited source, so this is schema-valid despite not being a real
        # citation.
        story_plan["sources"].insert(
            0,
            {
                "source_id": "manual-image-selection",
                "article_url": f"https://vimob.sbs/news-story/clusters/{cluster['cluster_id']}",
                "title": "Ảnh do editor chọn thủ công",
                "image_urls": list(manual_image_urls),
            },
        )

    request = {"story_plan": story_plan}
    # CreateVideoProjectRequest.resolution is a sibling of story_plan, not
    # part of it -- omit entirely (not even null) when the template didn't
    # set one, so vimo-ai falls back to its own default frame instead of
    # rejecting an explicit null.
    resolution = plan.get("resolution")
    if resolution:
        request["resolution"] = resolution
    return request
