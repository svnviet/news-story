"""Shadow-pipeline stage 5: Map Facts to Roles.

Runs only after StoryStructureSelector has already picked one structure --
this module never decides which structure to use, only which eligible fact
(if any) goes into each of that structure's roles. A role with no matching
fact is simply left unassigned rather than backfilled with something
irrelevant just to look complete (see docs/scriptplan-generation-flow.html,
"never fill a slot just because it exists").

Content roles (problem/action/impact/significance) hold EVERY matching
eligible fact, not just the single best one -- a more engaging, detailed
video benefits from all the concrete actions/consequences a cluster
actually has, not just one representative example of each. Only the
structure's single anchor role (core_event/headline_fact/
latest_development) stays singular, since a story has exactly one central
event even when it has many actions or consequences flowing from it.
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


def _rank(facts: list[dict]) -> list[dict]:
    return sorted(
        facts,
        key=lambda fact: float((fact.get("priority") or {}).get("score", 0.0)),
        reverse=True,
    )


def map_facts_to_roles(structure: dict, signals: dict) -> dict[str, object]:
    eligible = signals["eligible_facts"]
    action_facts = signals["action_facts"]
    consequence_facts = signals["consequence_facts"]
    role_ids = {role["id"] for role in structure["roles"]}
    assigned: dict[str, object] = {}
    used_ids: set = set()

    def assign_single(role_id, facts):
        fact = _top(facts, used_ids)
        if fact is None:
            return
        assigned[role_id] = fact
        used_ids.add(fact.get("fact_id"))

    def assign_all(role_id, facts):
        pool = _rank([fact for fact in facts if fact.get("fact_id") not in used_ids])
        if not pool:
            return
        assigned[role_id] = pool
        used_ids.update(fact.get("fact_id") for fact in pool)

    # Anchor first: a story has exactly one central event, and the
    # catch-all role below needs it as the topic reference regardless of
    # whether it happens to also match action/impact markers.
    core_role = next(
        (r for r in ("headline_fact", "core_event", "latest_development") if r in role_ids),
        None,
    )
    if core_role:
        assign_single(core_role, eligible)

    if "problem" in role_ids:
        # Deliberately no "or eligible" fallback: if every eligible fact is
        # an action or a consequence, there's simply no distinct
        # problem/context fact to report -- leaving this role unassigned is
        # correct, not a bug to paper over by handing it action/impact's
        # own facts and starving those roles.
        non_action = [
            fact
            for fact in eligible
            if fact not in action_facts and fact not in consequence_facts
        ]
        assign_all("problem", non_action)
    if "action" in role_ids:
        assign_all("action", action_facts)
    if "impact" in role_ids:
        assign_all("impact", consequence_facts)
    if "significance" in role_ids:
        assign_all("significance", consequence_facts)

    catch_all_role = next(
        (r for r in ("supporting_details", "context") if r in role_ids), None
    )
    if catch_all_role:
        anchor = assigned.get(core_role) if core_role else next(iter(assigned.values()), None)
        if isinstance(anchor, list):
            anchor = anchor[0] if anchor else None
        remaining = [fact for fact in eligible if fact.get("fact_id") not in used_ids]
        if anchor is not None:
            remaining = [fact for fact in remaining if _shares_topic(fact, anchor)]
        # No count cap -- every eligible, topically-relevant fact is kept.
        # Keeping the content a coherent story needs outranks hitting any
        # particular fact count or duration target (see
        # docs/scriptplan-generation-flow.html).
        assigned[catch_all_role] = remaining

    return assigned
