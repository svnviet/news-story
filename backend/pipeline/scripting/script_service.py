import uuid
from datetime import datetime, timezone

from pipeline.context.content_context_builder import ContentContextBuilder

from .originality_validator import OriginalityValidator
from .script_renderer import ScriptRenderer
from .script_template import ScriptTemplateLoader


class ScriptService:
    def __init__(self, repository=None):
        self.repository = repository
        self.renderer = ScriptRenderer(ScriptTemplateLoader())
        self.validator = OriginalityValidator()
        self.content_context = ContentContextBuilder()

    def generate(self, fact_sheet: dict, source_items: list[dict], template_id="short-news", force=False):
        existing = None
        if self.repository and not force:
            existing = self.repository.find_draft(fact_sheet["_id"], fact_sheet["revision"])
            if existing and existing.get("generation_context"):
                return existing
        selected_template = self.select_template(fact_sheet) if template_id == "short-news" else template_id
        meaningful_facts = fact_sheet.get("confirmed_facts", []) + fact_sheet.get("single_source_facts", [])
        if not meaningful_facts:
            return self._insufficient_project(fact_sheet, selected_template)
        generation_context = self.content_context.build(fact_sheet, source_items)
        content, citations = self.renderer.render(fact_sheet, selected_template, generation_context)
        validation = self.validator.validate(content["full_script"], source_items)
        # Length constraint comes from the resolved template's `duration:`
        # block, not a fixed instance -- see ScriptRenderer.duration_policy().
        validation.update(self.renderer.duration_policy(fact_sheet, selected_template).validate(content["full_script"]))
        validation.update(
            all_claims_cited=all(c.get("fact_id") and c.get("source_item_ids") for c in citations),
            contains_unverified_claim=False,
        )
        validation["passed"] = validation["passed"] and validation["all_claims_cited"] and validation["duration_passed"]
        now = datetime.now(timezone.utc)
        project = {
            "project_id": str(uuid.uuid4()),
            "cluster_id": fact_sheet["cluster_id"],
            "fact_sheet_id": fact_sheet.get("_id"),
            "fact_sheet_revision": fact_sheet["revision"],
            "format": "youtube_short",
            "template_id": selected_template,
            "language": "vi",
            "status": "needs_rewrite" if not validation["passed"] else "draft",
            "content": content,
            "generation_context": generation_context,
            "citations": citations,
            "validation": validation,
            "created_at": now,
            "updated_at": now,
        }
        if self.repository and existing:
            project["project_id"] = existing["project_id"]
            project["created_at"] = existing.get("created_at", now)
            return self.repository.update(existing["project_id"], project)
        return self.repository.create(project) if self.repository else project

    @staticmethod
    def select_template(fact_sheet: dict) -> str:
        if fact_sheet.get("timeline"):
            return "timeline-news"
        if fact_sheet.get("conflicting_facts"):
            return "developing-conflict"
        if len(fact_sheet.get("confirmed_facts", [])) >= 2:
            return "multi-source-news"
        return "single-source-update"

    def _insufficient_project(self, fact_sheet: dict, template_id: str) -> dict:
        now = datetime.now(timezone.utc)
        project = {
            "project_id": str(uuid.uuid4()),
            "cluster_id": fact_sheet["cluster_id"],
            "fact_sheet_id": fact_sheet.get("_id"),
            "fact_sheet_revision": fact_sheet["revision"],
            "format": "youtube_short",
            "template_id": template_id,
            "language": "vi",
            "status": "insufficient_data",
            "content": {"title": fact_sheet["event"]["title"], "full_script": ""},
            "citations": [],
            "validation": {
                "passed": False,
                "all_claims_cited": False,
                "contains_unverified_claim": False,
                **self.renderer.duration_policy(fact_sheet, template_id).validate(""),
                "errors": ["No meaningful facts available"],
                "reason": "No meaningful facts available",
            },
            "created_at": now,
            "updated_at": now,
        }
        return self.repository.create(project) if self.repository else project
