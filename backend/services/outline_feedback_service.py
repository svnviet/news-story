"""Keep what the script writer did with a proposed outline, for a person to review."""

import logging

logger = logging.getLogger(__name__)

_FIELDS = ("source", "template_id", "suggested", "chosen", "repeats_removed",
           "left_out", "not_told", "added")


class OutlineFeedbackService:
    def __init__(self, vimo_client, repository):
        self.client, self.cases = vimo_client, repository

    def collect(self, cluster_id: str, project_id: str, story_plan: dict | None) -> bool:
        """Never raises: feedback must not break a video that is being made."""
        if not (story_plan or {}).get("narrative_template"):
            return False
        try:
            feedback = self.client.get_outline_feedback(project_id)
            # "fallback" means the writer did not decide anything: nothing to learn.
            if not feedback or feedback.get("source") != "model":
                return False
            self.cases.add(project_id, {
                "cluster_id": cluster_id,
                **{key: feedback.get(key) for key in _FIELDS},
                # The feedback names facts by id only, so keep what each id said.
                "facts": {f["fact_id"]: f["statement"] for f in story_plan.get("facts") or []},
            })
            return True
        except Exception:
            logger.warning("outline feedback not recorded for %s", project_id, exc_info=True)
            return False
