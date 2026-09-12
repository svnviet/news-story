"""Shadow-pipeline stage 1: Content Analysis.

Looks at the facts a cluster actually has -- before any story structure is
even considered -- and answers simple yes/no questions about what *kind* of
content is present: is there a decision/action, a consequence, a dispute,
a multi-point timeline? StoryStructureSelector uses these signals to decide
which structures are even worth generating as candidates; nothing here
picks a main event or assigns facts to roles yet.

This is a preview/review-only pipeline (see story_structure_builder.py) --
it does not touch ScriptContextBuilder/ScriptPlanner and must never be
imported by them.
"""

import re
import unicodedata

from .script_context_builder import _has_content_value

# Reuses the same normalization convention as script_context_builder.py
# (casefold, strip accents, collapse to alnum) so marker matching stays
# consistent across both the production and shadow pipelines.
_ACTION_MARKERS = (
    "quyet dinh",
    "ban hanh",
    "yeu cau",
    "chi dao",
    "xu ly",
    "khoi to",
    "bat giu",
    "tam giu",
    "thu hoi",
    "dinh chi",
    "cong dien",
    "phe duyet",
    "ky ket",
)
_CONSEQUENCE_MARKERS = (
    "thiet hai",
    "thuong vong",
    "tu vong",
    "bi thuong",
    "anh huong",
    "gay ra",
    "khien",
    "dan den",
)


def _normalize(text: str) -> str:
    value = "".join(
        char
        for char in unicodedata.normalize("NFD", (text or "").casefold())
        if unicodedata.category(char) != "Mn"
    ).replace("đ", "d")
    return re.sub(r"\s+", " ", re.sub(r"[^a-z0-9]+", " ", value)).strip()


def _matches_any(sentence: str, markers: tuple[str, ...]) -> bool:
    normalized = _normalize(sentence)
    return any(marker in normalized for marker in markers)


class ContentAnalyzer:
    def analyze(self, candidates: list[dict], conflicts: list[dict], timeline: list[dict]) -> dict:
        """`candidates` is confirmed+single facts already run through
        FactRelevanceFilter (same input ScriptContextBuilder.build() uses).
        Returns the signal dict StoryStructureSelector reads -- eligible
        facts plus which content "shapes" are present."""
        eligible = [fact for fact in candidates if _has_content_value(fact)]
        action_facts = [
            fact for fact in eligible if _matches_any(fact.get("sentence"), _ACTION_MARKERS)
        ]
        consequence_facts = [
            fact
            for fact in eligible
            if _matches_any(fact.get("sentence"), _CONSEQUENCE_MARKERS)
        ]
        return {
            "eligible_facts": eligible,
            "action_facts": action_facts,
            "consequence_facts": consequence_facts,
            "has_action": bool(action_facts),
            "has_consequence": bool(consequence_facts),
            "has_conflict": bool(conflicts),
            "has_timeline": len(timeline) >= 2,
        }
