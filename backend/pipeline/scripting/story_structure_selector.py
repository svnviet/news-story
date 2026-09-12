"""Shadow-pipeline stages 3-4: Candidate Story Structures + Select Best
Structure.

Deliberately two small, separate functions rather than one -- the review
page (see docs/scriptplan-generation-flow.html's rollout section) shows
*both* the full candidate list and which one was picked and why, so an
editor evaluating this pipeline can see the road not taken, not just the
final answer.
"""

from .story_structures import STORY_STRUCTURES


def generate_candidate_structures(signals: dict) -> list[dict]:
    """Every structure whose applies_to(signals) passes -- "breaking" always
    qualifies as long as there's at least one eligible fact, so the list is
    never empty when there's anything to say at all."""
    return [
        structure
        for structure in STORY_STRUCTURES
        if structure["applies_to"](signals)
    ]


def select_best_structure(candidates: list[dict]) -> dict | None:
    """First non-fallback candidate wins, in STORY_STRUCTURES' priority
    order (candidates is already filtered to that order). Falls back to
    "breaking" only when nothing more specific applies. Returns None only
    if `candidates` itself is empty (no eligible facts at all -- signals a
    shadow-pipeline INSUFFICIENT upstream)."""
    if not candidates:
        return None
    for structure in candidates:
        if not structure.get("is_fallback"):
            return structure
    return candidates[0]
