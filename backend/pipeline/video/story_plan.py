"""Map a story_intelligence cluster + its Script Plan into news-vimo-ai's
StoryPlan contract (packages/contracts/src/video.contracts.ts in the
Vimo-ai repo) -- the input vimo-ai's own SCRIPT_GENERATION LLM stage
consumes. news-story's pipeline stops here: it does not write final
Vietnamese prose itself (see pipeline/scripting/script_planner.py) --
vimo-ai's SCRIPT_GENERATION stage is the only place that happens.

The Script Plan (pipeline/scripting/script_planner.py -- ScriptPlanner) is
generated first; StoryPlan.facts are built directly from its selected
items (sentence_raw/fact_id/source_ids already resolved per item, no
citations-by-segment lookup needed).

Deliberately does not import from sync/ (story_intelligence/CLAUDE.md
forbids it except for VietnameseKeywordExtractor) -- duplicates the small
amount of vimo-ai-specific formatting logic sync/vimo_client.py also has
(same 5-scene/word-count formula) rather than sharing it across the
package boundary.
"""

MAX_FACTS = 10
TARGET_WPM = 140
# Mirrors vimo-ai's FakeScriptGenerator (server/src/video/fake-providers.ts):
# always 5 scenes, cycling through facts by index.
_SCENE_COUNT = 5


def _estimated_target_duration_seconds(facts, target_wpm=TARGET_WPM):
    """Word count of the 5-scene narration the (fake) generator will produce
    from these facts, converted to a target_duration_seconds that keeps the
    validator's word-count-vs-duration ratio near 1.0."""
    word_count = 0
    for index in range(_SCENE_COUNT):
        fact = facts[index % len(facts)]
        narration = f"Thông tin thứ {index + 1}: {fact['statement']}."
        word_count += len(narration.split())
    seconds = round(word_count / target_wpm * 60)
    return max(20, min(60, seconds))


# Script Plan certainty (5 values, see script_planner.py) -> StoryPlan's
# 2-value certainty enum vimo-ai actually accepts. "corroborated" is the
# only multi-source-backed value; everything else (single_source/attributed/
# disputed/uncertain) is "uncertain" from vimo-ai's point of view.
_CERTAINTY_TO_STORY_PLAN = {"corroborated": "confirmed"}


def build_story_plan(db, cluster, plan):
    """cluster: story_clusters document. plan: a script_plans document
    (ScriptPlanner.generate() output) -- StoryPlan.facts come directly from
    its selected `sections[].items[]` (each item already carries its own
    sentence_raw/fact_id/source_ids, no separate citations lookup needed).
    `plan` may be None/insufficient (no crash -- falls back to the headline,
    same as the old no-fact-sheet case)."""
    cluster_id = cluster["cluster_id"]
    headline = (cluster.get("canonical_title") or "").strip()[:160] or "Untitled"

    facts = [
        {
            "fact_id": item.get("fact_id") or f"{section['section']}_{index:02d}",
            # Kept short: only the first ~5 facts ever reach the (fake)
            # generator's narration (see _estimated_target_duration_seconds).
            "statement": item["sentence_raw"].strip()[:220],
            # Must match the single sources[] entry's "source_id" below
            # (cluster_id) -- vimo-ai validates every fact.source_ids value
            # resolves to a sources[] entry, and rejects the request
            # otherwise ("Unknown source_id"). item.get("source_ids") holds
            # the underlying per-article MongoDB item ids (see
            # fact_sheet_service.py's citation_source_item_ids), which don't
            # appear in sources[] under the current one-representative-
            # article-per-cluster simplification (see the comment below) --
            # using them here was the bug, not just their bson.ObjectId type.
            "source_ids": [cluster_id],
            "certainty": _CERTAINTY_TO_STORY_PLAN.get(item.get("certainty"), "uncertain"),
        }
        for section in (plan or {}).get("sections") or []
        # "hook" deliberately excluded -- its item is a mirror of
        # main_event's top fact (script_planner.py), same fact_id, would
        # duplicate it here. "conflicting_information"/"unknown"/"closing"
        # also excluded -- disputed or explicitly uncertain content isn't
        # narration-ready. "timeline" IS included: it's ScriptPlanner's own
        # curated dated milestones (script_planner.py's _distinct_timeline),
        # not raw/unreviewed content, and previously being dropped here left
        # StoryPlan with only whatever facts main_event/key_details/
        # explanation had -- as little as a single fact when those sections
        # were thin or empty, even though the plan had more to say.
        if section["section"] in ("main_event", "key_details", "explanation", "timeline")
        for index, item in enumerate(section["items"], start=1)
        if item.get("sentence_raw")
    ][:MAX_FACTS]
    if not facts:
        # No plan yet, or every section was empty -- fall back to the
        # headline so the StoryPlan schema's "facts: min 1" is still met.
        facts = [{"fact_id": "fact_01", "statement": headline, "source_ids": [cluster_id], "certainty": "uncertain"}]

    representative = db.source_items.find_one({"_id": cluster.get("representative_item_id")}) or {}
    images = list(db.cluster_images.find({"cluster_id": cluster_id}).sort("position", 1))
    image_urls = [image["image_url"] for image in images if image.get("image_url")]

    return {
        "story_plan": {
            "story_plan_id": cluster_id,
            "story_plan_version": 1,
            "language": "vi-VN",
            "category": cluster.get("category_id") or "general",
            "event_type": "story-cluster",
            "headline": headline,
            "target_duration_seconds": _estimated_target_duration_seconds(facts),
            "facts": facts,
            # Simplification: attributes every fact (regardless of which
            # article(s) it was actually confirmed from -- Fact.
            # citation_source_item_ids) to the cluster's single
            # representative article. Multi-source per-fact provenance
            # would need a sources[] entry per cited article; not needed
            # for vimo-ai to accept and process the plan.
            "sources": [
                {
                    "source_id": cluster_id,
                    "article_url": representative.get("canonical_url") or "https://example.com",
                    "title": headline,
                    "image_urls": image_urls,
                }
            ],
            "editorial_profile": {
                "tone": "neutral",
                "style": "television_news",
                "sentence_style": "short",
                "target_wpm": TARGET_WPM,
            },
        }
    }
