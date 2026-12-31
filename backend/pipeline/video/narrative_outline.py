"""Propose an outline (which fact goes in which part) for the script writer.

The template's ``narrative_outline`` says what belongs in each part; the script
service decides the final layout. Nothing is rewritten here.
"""

import re
import unicodedata

from pipeline.facts.fact_similarity import canonical_names, figures, figures_conflict, same_wording
from pipeline.facts.place_guard import places_conflict


def _tokens(text: str) -> set[str]:
    return set(re.findall(r"\w+", unicodedata.normalize("NFC", canonical_names(text)).casefold()))


def drop_repeats(facts: list[dict]) -> list[dict]:
    """The script service does not remove repeats of facts an outline names, so
    keep only the first of two facts that say the same thing."""
    kept = []
    for fact in facts:
        text, tokens = fact["statement"], _tokens(fact["statement"])
        if not any(
            same_wording(tokens, _tokens(other["statement"]))
            and not figures_conflict(figures(text), figures(other["statement"]))
            and not places_conflict(text, other["statement"])
            for other in kept
        ):
            kept.append(fact)
    return kept


def build_outline(template_id: str, outline: dict, facts: list[dict], plan: dict) -> dict | None:
    """``facts`` are StoryPlan facts. A part with no fact is left out."""
    planned = {
        section.get("section"): [str(i.get("fact_id")) for i in section.get("items") or []]
        for section in plan.get("sections") or []
    }
    text = {f["fact_id"]: unicodedata.normalize("NFC", f["statement"]).casefold() for f in facts}
    claimed = {
        fact_id
        for part in outline["sections"] if part.get("words")
        for fact_id, sentence in text.items()
        if any(re.search(rf"(?<!\w){re.escape(word)}(?!\w)", sentence) for word in part["words"])
    }
    sections = []
    for part in outline["sections"]:
        if part.get("words"):
            ids = [f["fact_id"] for f in facts if f["fact_id"] in claimed and f["fact_type"] != "main_event"]
        elif part.get("plan_section"):
            ids = [i for i in planned.get(part["plan_section"], []) if i in text]
        elif part.get("first_of"):
            ids = [f["fact_id"] for f in facts if f["fact_type"] in part["first_of"]][:1]
        else:
            ids = [
                f["fact_id"] for f in facts
                if f["fact_type"] in part["fact_types"]
                and (f["fact_type"] == "main_event" or f["fact_id"] not in claimed)
            ]
        if ids:
            sections.append({"section_id": part["role"], "role": part["role"], "fact_ids": ids})
    return {"template_id": template_id, "sections": sections} if sections else None
