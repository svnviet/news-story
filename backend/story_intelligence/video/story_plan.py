"""Map a story_intelligence cluster + its fact sheet into news-vimo-ai's
StoryPlan contract (packages/contracts/src/video.contracts.ts in the
Vimo-ai repo) -- the input vimo-ai's SCRIPT_GENERATION stage consumes.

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


def build_story_plan(db, cluster, fact_sheet):
    """cluster: story_clusters document. fact_sheet: FactSheet-shaped dict
    (confirmed_facts preferred; single_source_facts as fallback when the
    cluster has no confirmed facts yet)."""
    cluster_id = cluster["cluster_id"]
    headline = (cluster.get("canonical_title") or "").strip()[:160] or "Untitled"

    confirmed = (fact_sheet or {}).get("confirmed_facts") or []
    single_source = (fact_sheet or {}).get("single_source_facts") or []
    tagged_facts = [(fact, "confirmed") for fact in confirmed] or [(fact, "uncertain") for fact in single_source]

    facts = [
        {
            "fact_id": fact.get("fact_id") or f"fact_{i:02d}",
            # Kept short: only the first ~5 facts ever reach the (fake)
            # generator's narration (see _estimated_target_duration_seconds).
            "statement": (fact.get("sentence") or "").strip()[:220],
            "source_ids": [cluster_id],
            "certainty": certainty,
        }
        for i, (fact, certainty) in enumerate(tagged_facts[:MAX_FACTS], start=1)
        if fact.get("sentence")
    ]
    if not facts:
        # No fact sheet yet, or every fact was empty -- fall back to the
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
