"""Map a story_intelligence cluster + its already-rendered script into
news-vimo-ai's StoryPlan contract (packages/contracts/src/video.contracts.ts
in the Vimo-ai repo) -- the input vimo-ai's SCRIPT_GENERATION stage consumes.

The script (pipeline/scripting/ -- ScriptService) is generated first;
StoryPlan.facts are built from its rendered, category-styled narration
(main_event/key_details/explanation), not derived independently from the raw
fact sheet. Two pipelines used to read the same fact sheet in parallel and
produce unrelated outputs -- vimo-ai's own SCRIPT_GENERATION stage never saw
any of this repo's category tone/wording. Now it does.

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


def build_story_plan(db, cluster, script):
    """cluster: story_clusters document. script: a script_projects document
    (ScriptService.generate() output) -- StoryPlan.facts come from its
    already-rendered `content` (main_event/key_details -> "confirmed",
    explanation -> "uncertain", mirroring the source-corroboration split
    ScriptContextBuilder already made), paired back to their citations for
    source_ids/fact_id. `script` may be None/insufficient (no crash --
    falls back to the headline, same as the old no-fact-sheet case)."""
    cluster_id = cluster["cluster_id"]
    headline = (cluster.get("canonical_title") or "").strip()[:160] or "Untitled"

    content = (script or {}).get("content") or {}
    citations_by_segment = {c["script_segment"]: c for c in (script or {}).get("citations") or []}

    def _facts_from_section(section_name, certainty):
        return [
            {
                "fact_id": citations_by_segment.get(f"{section_name}_{index}", {}).get("fact_id") or f"{section_name}_{index:02d}",
                # Kept short: only the first ~5 facts ever reach the (fake)
                # generator's narration (see _estimated_target_duration_seconds).
                "statement": text.strip()[:220],
                "source_ids": citations_by_segment.get(f"{section_name}_{index}", {}).get("source_item_ids") or [cluster_id],
                "certainty": certainty,
            }
            for index, text in enumerate(content.get(section_name) or [], start=1)
            if text
        ]

    facts = (
        _facts_from_section("main_event", "confirmed")
        + _facts_from_section("key_details", "confirmed")
        + _facts_from_section("explanation", "uncertain")
    )[:MAX_FACTS]
    if not facts:
        # No script yet, or every section was empty -- fall back to the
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
