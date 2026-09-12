"""Shadow-pipeline stage 5: Map Facts to Roles.

Runs only after StoryStructureSelector has already picked one structure --
this module never decides which structure to use, only which eligible fact
(if any) goes into each of that structure's roles. A role with no matching
fact is simply left unassigned rather than backfilled with something
irrelevant just to look complete (see docs/scriptplan-generation-flow.html,
"never fill a slot just because it exists").
"""

from pipeline.preprocessing.vietnamese_normalizer import VietnameseNormalizer

_normalizer = VietnameseNormalizer()


def _important_tokens(sentence: str) -> set[str]:
    return set(_normalizer.normalize(str(sentence or "")).important_tokens)


def _shares_topic(fact: dict, anchor: dict) -> bool:
    fact_tokens = _important_tokens(fact.get("sentence"))
    anchor_tokens = _important_tokens(anchor.get("sentence"))
    return bool(fact_tokens and anchor_tokens and fact_tokens & anchor_tokens)


def _top(facts: list[dict], exclude: set) -> dict | None:
    pool = [fact for fact in facts if fact.get("fact_id") not in exclude]
    if not pool:
        return None
    return max(
        pool,
        key=lambda fact: (
            float((fact.get("priority") or {}).get("score", 0.0)),
            -len(str(fact.get("sentence") or "")),
        ),
    )


# Upper bound only -- see docs/scriptplan-generation-flow.html's "Template /
# Duration Constraints" box: this caps how many facts a catch-all role
# (supporting_details/context) can hold, it does not require filling it.
# The real budget cut still happens afterward in
# story_structure_builder.py's duration step.
MAX_SUPPORTING_FACTS = 6


def map_facts_to_roles(structure: dict, signals: dict) -> dict[str, object]:
    eligible = signals["eligible_facts"]
    action_facts = signals["action_facts"]
    consequence_facts = signals["consequence_facts"]
    role_ids = {role["id"] for role in structure["roles"]}
    assigned: dict[str, dict] = {}
    used_ids: set = set()

    def assign(role_id, fact):
        if fact is None:
            return
        assigned[role_id] = fact
        used_ids.add(fact.get("fact_id"))

    if "problem" in role_ids:
        non_action = [
            fact
            for fact in eligible
            if fact not in action_facts and fact not in consequence_facts
        ]
        assign("problem", _top(non_action, used_ids) or _top(eligible, used_ids))
    if "action" in role_ids:
        assign("action", _top(action_facts, used_ids))
    if "impact" in role_ids:
        assign("impact", _top(consequence_facts, used_ids))

    core_role = next(
        (r for r in ("headline_fact", "core_event", "latest_development") if r in role_ids),
        None,
    )
    if core_role:
        assign(core_role, _top(eligible, used_ids))

    if "significance" in role_ids:
        assign("significance", _top(consequence_facts, used_ids))

    catch_all_role = next(
        (r for r in ("supporting_details", "context") if r in role_ids), None
    )
    if catch_all_role:
        anchor = next(iter(assigned.values()), None)
        remaining = [fact for fact in eligible if fact.get("fact_id") not in used_ids]
        if anchor is not None:
            remaining = [fact for fact in remaining if _shares_topic(fact, anchor)]
        assigned[catch_all_role] = remaining[:MAX_SUPPORTING_FACTS]

    return assigned
