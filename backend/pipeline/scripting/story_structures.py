"""Shadow-pipeline stage 2 data: the story structures a template makes
*available*, not a structure it forces. Each entry names its roles (ordered,
each either required or optional) and an `applies_to(signals)` check against
ContentAnalyzer's output.

Order in STORY_STRUCTURES is priority order for StoryStructureSelector: the
first applicable, non-fallback structure wins over a more generic one.
"breaking" is the only structure with is_fallback=True -- it applies
whenever there's at least one eligible fact, so there's always some
structure to fall back to, but it never outranks a more specific structure
that also applies.
"""

STORY_STRUCTURES = [
    {
        "id": "problem_action_impact",
        "name": "Problem → Action → Impact",
        "roles": [
            {"id": "problem", "required": True},
            {"id": "action", "required": True},
            {"id": "impact", "required": False},
        ],
        "applies_to": lambda signals: signals["has_action"] and signals["has_consequence"],
    },
    {
        "id": "timeline_development",
        "name": "Timeline / Development",
        "roles": [
            {"id": "latest_development", "required": True},
            {"id": "timeline", "required": True},
            {"id": "context", "required": False},
        ],
        "applies_to": lambda signals: signals["has_timeline"],
    },
    {
        "id": "why_it_matters",
        "name": "Why it matters",
        "roles": [
            {"id": "headline_fact", "required": True},
            {"id": "significance", "required": True},
            {"id": "context", "required": False},
        ],
        "applies_to": lambda signals: signals["has_consequence"],
    },
    {
        "id": "breaking",
        "name": "Breaking / What happened",
        "roles": [
            {"id": "core_event", "required": True},
            {"id": "supporting_details", "required": False},
        ],
        "applies_to": lambda signals: bool(signals["eligible_facts"]),
        "is_fallback": True,
    },
]
