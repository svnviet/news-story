"""Losslessly adapt an Editorial Plan to vimo-ai's StoryPlan contract.

The Editorial Plan owns every content decision: selection, wording, order,
certainty, provenance, and duration.  This module only changes the JSON shape.
It must never truncate, re-rank, or invent editorial content; the only
rewriting is fact_condenser.py merging facts that already exist.
"""

from pipeline.scripting.script_template import ScriptTemplateLoader
from repositories.source_item_repository import mongo_id
from settings.config import STORY_PLAN_IMAGE_CAPTIONS, STORY_PLAN_NARRATIVE_TEMPLATE
from settings.exceptions import TemplateNotFound

from .fact_condenser import condense_facts
from .image_captions import build_image_entries
from .narrative_outline import build_outline, drop_repeats

# Editorial Plan section -> StoryPlan fact_type. qa_question holds a template's
# canonical question; every other section (including a question's own answer
# section) is evidence under its own role, defaulting to key_detail.
_FACT_TYPE_BY_SECTION = {
    "main_event": "main_event",
    "key_details": "key_detail",
    "explanation": "explanation",
    "timeline": "timeline",
    "qa_question": "question",
    "conflicting_information": "conflict",
    "unknown": "unknown",
}


_CERTAINTY_TO_STORY_PLAN = {
    "corroborated": "confirmed",
    "single_source": "probable",
    "attributed": "probable",
    "disputed": "uncertain",
    "uncertain": "uncertain",
}


def _selected_items(plan):
    """Yield (fact_id, item, section) once, in the exact order chosen by the planner.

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
            yield fact_id, item, section_name


def _build_image_sources(db, source_ids, with_captions=False):
    """`with_captions` adds `article_title` + `images` (url, caption, credit)
    beside `image_urls`, same order. Off by default: the video service must
    accept those fields first (docs/vimo-story-plan-image-captions.md)."""
    converted_ids = [mongo_id(source_id) for source_id in source_ids]
    rows_by_source = {source_id: [] for source_id in source_ids}
    if converted_ids:
        images = db.cluster_images.find(
            {"source_item_id": {"$in": converted_ids}}
        ).sort("position", 1)
        for image in images:
            source_id = str(image.get("source_item_id"))
            if source_id in rows_by_source and image.get("image_url"):
                rows_by_source[source_id].append(image)
    titles = {}
    if with_captions and converted_ids:
        titles = {
            str(item["_id"]): item.get("title_raw")
            for item in db.source_items.find(
                {"_id": {"$in": converted_ids}}, {"title_raw": 1}
            )
        }
    sources = []
    for source_id, rows in rows_by_source.items():
        if with_captions:
            entries = build_image_entries(rows)
            if not entries:
                continue
            source = {
                "source_id": source_id,
                "image_urls": [entry["url"] for entry in entries],
                "images": entries,
            }
            if titles.get(source_id):
                source["article_title"] = titles[source_id][:300]
            sources.append(source)
        elif rows:
            sources.append(
                {"source_id": source_id, "image_urls": [row["image_url"] for row in rows]}
            )
    return sources


_MAX_HEADLINE_CHARS = 160  # Vimo's StoryPlan headline limit


def _fit_headline(headline: str) -> str:
    """Policy clusters are titled after the legal document ("Sửa đổi, bổ sung
    một số điều của Nghị định số 112/2017/NĐ-CP ngày ... của Chính phủ ..."),
    routinely 200+ characters. Rejecting those made auto-publish skip every
    such cluster, so the policy channel almost never published (observed
    2026-11-13). The headline is only the plan's label, so shorten it at a
    word boundary instead."""
    if len(headline) <= _MAX_HEADLINE_CHARS:
        return headline
    cut = headline[: _MAX_HEADLINE_CHARS - 1]
    if " " in cut:
        cut = cut.rsplit(" ", 1)[0]
    return cut.rstrip(" ,;:-") + "…"


def _outline_config(plan, category):
    """The template's narrative_outline, when one should be sent for this category."""
    if not (STORY_PLAN_NARRATIVE_TEMPLATE and plan.get("template_id")):
        return None
    try:
        template = ScriptTemplateLoader().load(plan["template_id"], category)
    except TemplateNotFound:
        return None
    outline = template.get("narrative_outline")
    return outline if outline and category in outline["categories"] else None


def build_story_plan(
    db, cluster, plan, manual_image_urls=None, metric_grouper=None
):
    """Convert an existing Editorial Plan without making content decisions.

    Selected facts are then condensed (fact_condenser.py): duplicate/standalone
    timeline facts folded into related facts, and -- only if ``metric_grouper``
    is injected -- the same metric at several dates reduced to its newest.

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
    headline = _fit_headline(headline)

    facts = []
    for fact_id, item, section in _selected_items(plan):
        facts.append(
            {
                "fact_id": str(fact_id),
                "fact_type": _FACT_TYPE_BY_SECTION.get(section, "key_detail"),
                # Deliberately verbatim: Step 6.1 is not another writer.
                "statement": item["sentence_raw"],
                # Internal only (merging + image lookup); never sent.
                "source_ids": list(
                    dict.fromkeys(str(s) for s in item.get("source_ids") or [])
                ),
                "certainty": _CERTAINTY_TO_STORY_PLAN.get(
                    item.get("certainty"), "uncertain"
                ),
            }
        )

    if not facts:
        raise ValueError("Editorial Plan contains no selected facts")

    facts, _ = condense_facts(facts, metric_grouper)
    category = cluster.get("category_id") or plan.get("category_id") or "general"
    outline = _outline_config(plan, category)
    if outline:
        facts = drop_repeats(facts)
    image_sources = _build_image_sources(
        db,
        list(dict.fromkeys(s for fact in facts for s in fact["source_ids"])),
        with_captions=STORY_PLAN_IMAGE_CAPTIONS,
    )

    duration = plan.get("duration") or {}
    target_duration = duration.get("recommended_seconds")
    if target_duration is None:
        target_duration = duration.get("preferred_seconds")
    if target_duration is None:
        raise ValueError("Editorial Plan target duration is required")
    if duration.get("open"):
        # vimo-ai requires a target of at least 10s; with no template length it is only an estimate
        # (half of the planner's figure: the compression legal-long was calibrated to).
        target_duration = max(10, round(target_duration / 2))
    if duration.get("enforce"):
        # Fixed-length template: the word-count estimate may not leave the window.
        target_duration = min(
            max(target_duration, duration["min_seconds"]), duration["max_seconds"]
        )

    if manual_image_urls:
        # Not cited by any fact -- an uncited image pool, first in line.
        image_sources.insert(
            0,
            {
                "source_id": "manual-image-selection",
                "image_urls": list(manual_image_urls),
            },
        )

    story_plan = {
        "story_plan_id": cluster["cluster_id"],
        # The Fact Sheet revision is the stable content revision from
        # which this Editorial Plan was generated.
        "story_plan_version": int(plan.get("fact_sheet_revision") or 1),
        "language": "vi-VN",
        "category": category,
        "headline": headline,
        "target_duration_seconds": target_duration,
        "facts": [
            {key: fact[key] for key in ("fact_id", "fact_type", "statement", "certainty")}
            for fact in facts
        ],
        "image_sources": image_sources,
    }

    if outline:
        narrative = build_outline(plan["template_id"], outline, story_plan["facts"], plan)
        if narrative:
            story_plan["narrative_template"] = narrative

    request = {"story_plan": story_plan}
    # CreateVideoProjectRequest.resolution is a sibling of story_plan, not
    # part of it -- omit entirely (not even null) when the template didn't
    # set one, so vimo-ai falls back to its own default frame instead of
    # rejecting an explicit null.
    resolution = plan.get("resolution")
    if resolution:
        request["resolution"] = resolution
    return request
