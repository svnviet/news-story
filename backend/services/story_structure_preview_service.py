import logging

from pipeline.scripting.story_structure_builder import StoryStructureBuilder
from settings.exceptions import StoryIntelligenceError

log = logging.getLogger("story_api.story_structure_preview")


class FactSheetNotFound(StoryIntelligenceError):
    pass


class StoryStructurePreviewService:
    """Orchestrates the shadow pipeline: build a preview from the cluster's
    current Fact Sheet and store it separately from `script_plans`. Never
    raises past `generate` for anything other than a missing Fact Sheet --
    a bug in the shadow pipeline must not become a 500 for a page whose
    entire point is to be a safe, review-only side path (see
    docs/scriptplan-generation-flow.html)."""

    def __init__(self, facts_service, previews_repository, builder=None):
        self.facts = facts_service
        self.previews = previews_repository
        self.builder = builder or StoryStructureBuilder()

    def get_latest(self, cluster_id):
        return self.previews.get_latest_for_cluster(cluster_id)

    def generate(self, cluster_id: str, template_id: str = "short-news"):
        fact_sheet = self.facts.repository.get_latest(cluster_id)
        if not fact_sheet:
            raise FactSheetNotFound(cluster_id)
        try:
            preview = self.builder.build_preview(fact_sheet, template_id=template_id)
        except Exception:
            log.exception(
                "story_structure_preview: shadow pipeline failed for cluster %s",
                cluster_id,
            )
            preview = {
                "cluster_id": cluster_id,
                "fact_sheet_id": fact_sheet.get("_id"),
                "fact_sheet_revision": fact_sheet.get("revision"),
                "template_id": template_id,
                "status": "ERROR",
                "error": "Shadow pipeline raised an exception -- see server logs.",
            }
        return self.previews.save(preview)
