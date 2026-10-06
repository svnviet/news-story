class StoryIntelligenceError(Exception):
    """Base error for the story_intelligence module."""


class SourceItemNotFound(StoryIntelligenceError):  # noqa: N818
    pass


class ClusterNotFound(StoryIntelligenceError):  # noqa: N818
    pass


class TemplateNotFound(StoryIntelligenceError):  # noqa: N818
    pass


class ClusterGroupNotFound(StoryIntelligenceError):  # noqa: N818
    pass
