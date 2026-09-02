from datetime import timedelta

from domain.source_item import SourceItem
from settings.config import (
    CANDIDATE_WINDOW_HOURS_DEFAULT,
    CANDIDATE_WINDOW_HOURS_EXTENDED,
    EXTENDED_WINDOW_CATEGORIES,
    MAX_CANDIDATES,
)


class CandidateFinder:
    def __init__(self, cluster_repository):
        self.clusters = cluster_repository

    def find(self, item: SourceItem) -> list[dict]:
        hours = (
            CANDIDATE_WINDOW_HOURS_EXTENDED
            if item.category_id in EXTENDED_WINDOW_CATEGORIES
            else CANDIDATE_WINDOW_HOURS_DEFAULT
        )
        # Do not require an exact token intersection here. Cross-publisher
        # headlines frequently use synonyms or a different angle for the same
        # event. The old gate discarded those clusters before vector scoring
        # could run at all. The repository already bounds this temporal/category
        # candidate set, so the similarity stage is the correct place to rank it.
        return self.clusters.find_candidates(
            item.category_id, item.published_at - timedelta(hours=hours), MAX_CANDIDATES
        )
