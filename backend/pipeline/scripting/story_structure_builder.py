"""Shadow pipeline entry point -- Content Analysis -> Candidate Story
Structures -> Select Best Structure -> Map Facts to Roles -> constraints ->
duration cutting -> status.

This is a REVIEW-ONLY pipeline (see docs/scriptplan-generation-flow.html's
"Chiến lược triển khai" section): its output is a preview, never written to
`script_plans`, and nothing in the video-generation flow reads it. Building
one must never affect or block the production ScriptPlanner path -- callers
should treat any exception from `build_preview` as non-fatal (see
StoryStructurePreviewService).

Reuses ScriptContextBuilder.build() for the parts explicitly kept unchanged
per the spec (FactRelevanceFilter, conflict/unknown validity, raw timeline)
instead of re-implementing them -- that's the same pure, side-effect-free
call ScriptPlanner already makes, so calling it again here for a preview
does not touch or duplicate the production logic it decides with.
"""

import uuid
from datetime import datetime, timezone

from .content_analyzer import ContentAnalyzer
from .duration_validator import ScriptDurationValidator
from .fact_role_mapper import map_facts_to_roles
from .script_context_builder import ScriptContextBuilder
from .script_template import ScriptTemplateLoader
from .story_structure_selector import generate_candidate_structures, select_best_structure

# Roles whose fact is the anchor of the structure -- these are the "main_event
# equivalent" for this pipeline and are never trimmed by duration cutting,
# mirroring ScriptPlanner._fit_duration_budget()'s main_event exemption.
_PROTECTED_ROLES = {"core_event", "headline_fact", "latest_development", "problem", "action"}


def _item_from_fact(fact: dict, confirmed_ids: set) -> dict:
    return {
        "fact_id": fact.get("fact_id"),
        "sentence_raw": fact.get("sentence") or "",
        "certainty": "corroborated" if fact.get("fact_id") in confirmed_ids else "single_source",
        "source_ids": fact.get("citation_source_item_ids", []),
    }


class StoryStructureBuilder:
    def __init__(self, context_builder: ScriptContextBuilder | None = None, loader=None):
        self.context_builder = context_builder or ScriptContextBuilder()
        self.content_analyzer = ContentAnalyzer()
        self.loader = loader or ScriptTemplateLoader()

    def build_preview(self, fact_sheet: dict, template_id: str = "short-news") -> dict:
        ctx = self.context_builder.build(fact_sheet)
        candidates = ctx["confirmed"] + ctx["single"]
        signals = self.content_analyzer.analyze(candidates, ctx["conflicts"], ctx["timeline"])

        category_id = (fact_sheet.get("event") or {}).get("category_id")
        template = self.loader.load(template_id, category_id)
        duration_cfg = template.get("duration") or {}
        validator = ScriptDurationValidator(
            target_seconds=duration_cfg.get("preferred_seconds"),
            min_seconds=duration_cfg.get("min_seconds"),
            max_seconds=duration_cfg.get("max_seconds"),
        )

        candidate_structures = generate_candidate_structures(signals)
        selected = select_best_structure(candidate_structures)

        if selected is None:
            return self._insufficient_result(fact_sheet, template_id, candidate_structures)

        roles = map_facts_to_roles(selected, signals)
        excluded = self._fit_duration_budget(roles, selected, validator)
        confirmed_ids = {fact.get("fact_id") for fact in ctx["confirmed"]}

        has_reviewable_uncertainty = bool(ctx["conflicts"] or ctx["unknowns"])
        status = "NEEDS_REVIEW" if has_reviewable_uncertainty else "READY_FOR_WRITER"

        return {
            "preview_id": f"preview_{uuid.uuid4().hex[:12]}",
            "cluster_id": fact_sheet["cluster_id"],
            "fact_sheet_id": fact_sheet.get("_id"),
            "fact_sheet_revision": fact_sheet.get("revision"),
            "template_id": template_id,
            "category_id": category_id,
            "status": status,
            "content_analysis": {
                "eligible_fact_count": len(signals["eligible_facts"]),
                "has_action": signals["has_action"],
                "has_consequence": signals["has_consequence"],
                "has_conflict": signals["has_conflict"],
                "has_timeline": signals["has_timeline"],
            },
            "candidate_structures": [
                {"id": s["id"], "name": s["name"], "is_fallback": s.get("is_fallback", False)}
                for s in candidate_structures
            ],
            "selected_structure": {"id": selected["id"], "name": selected["name"]},
            "roles": self._serialize_roles(roles, confirmed_ids),
            "excluded": excluded,
            "duration": {
                "preferred_seconds": validator.target_seconds,
                "min_seconds": validator.min_seconds,
                "max_seconds": validator.max_seconds,
            },
            "generated_at": datetime.now(timezone.utc),
        }

    def _insufficient_result(self, fact_sheet, template_id, candidate_structures):
        return {
            "preview_id": f"preview_{uuid.uuid4().hex[:12]}",
            "cluster_id": fact_sheet["cluster_id"],
            "fact_sheet_id": fact_sheet.get("_id"),
            "fact_sheet_revision": fact_sheet.get("revision"),
            "template_id": template_id,
            "category_id": (fact_sheet.get("event") or {}).get("category_id"),
            "status": "INSUFFICIENT",
            "content_analysis": {
                "eligible_fact_count": 0,
                "has_action": False,
                "has_consequence": False,
                "has_conflict": False,
                "has_timeline": False,
            },
            "candidate_structures": [
                {"id": s["id"], "name": s["name"], "is_fallback": s.get("is_fallback", False)}
                for s in candidate_structures
            ],
            "selected_structure": None,
            "roles": {},
            "excluded": [],
            "duration": None,
            "generated_at": datetime.now(timezone.utc),
        }

    @staticmethod
    def _serialize_roles(roles: dict, confirmed_ids: set) -> dict:
        serialized = {}
        for role_id, value in roles.items():
            if isinstance(value, list):
                serialized[role_id] = [
                    _item_from_fact(fact, confirmed_ids) for fact in value
                ]
            else:
                serialized[role_id] = _item_from_fact(value, confirmed_ids)
        return serialized

    @staticmethod
    def _fit_duration_budget(roles: dict, structure: dict, validator: ScriptDurationValidator) -> list[dict]:
        """Cuts the lowest-priority remaining fact first, regardless of
        which role it's in -- the opposite of ScriptPlanner's fixed
        section-priority order. Only catch-all list roles
        (supporting_details/context) are ever trimmed; single-fact roles
        named in _PROTECTED_ROLES are the structure's core and are never
        touched, same exemption main_event/hook get in the old pipeline."""
        max_words = int(validator.max_seconds * validator.WORDS_PER_SECOND)
        excluded = []

        def total_words():
            words = 0
            for role_id, value in roles.items():
                facts = value if isinstance(value, list) else [value]
                for fact in facts:
                    words += len(str(fact.get("sentence") or "").split())
            return words

        trimmable_role_ids = [
            role["id"]
            for role in structure["roles"]
            if role["id"] not in _PROTECTED_ROLES and isinstance(roles.get(role["id"]), list)
        ]
        while total_words() > max_words:
            # Find the single lowest-priority fact across every trimmable
            # (list-valued, non-core) role -- not "empty the first section
            # in a fixed order" like the old pipeline.
            worst = None
            worst_role = None
            for role_id in trimmable_role_ids:
                for fact in roles.get(role_id, []):
                    score = float((fact.get("priority") or {}).get("score", 0.0))
                    if worst is None or score < worst[0]:
                        worst = (score, fact)
                        worst_role = role_id
            if worst is None:
                break
            _, dropped = worst
            roles[worst_role].remove(dropped)
            excluded.append(
                {
                    "fact_id": dropped.get("fact_id"),
                    "role": worst_role,
                    "reason": "duration_budget_exceeded",
                }
            )
        return excluded
