class StoryIntelligenceError(Exception):
    """Base error for the story_intelligence module."""


class SourceItemNotFound(StoryIntelligenceError):  # noqa: N818
    pass


class ClusterNotFound(StoryIntelligenceError):  # noqa: N818
    pass


class FactSheetNotFound(StoryIntelligenceError):  # noqa: N818
    pass


class ScriptProjectNotFound(StoryIntelligenceError):  # noqa: N818
    pass


class StaleFactSheetRevision(StoryIntelligenceError):  # noqa: N818
    """Raised when a script references a fact_sheet revision that's since been superseded."""


class TemplateNotFound(StoryIntelligenceError):  # noqa: N818
    pass


class ScriptApprovalBlocked(StoryIntelligenceError):  # noqa: N818
    """Raised when §20's approval preconditions aren't met; carries the human-readable reasons."""

    def __init__(self, reasons: list[str]):
        self.reasons = reasons
        super().__init__("; ".join(reasons))
