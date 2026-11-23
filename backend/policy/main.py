"""One policy cycle: python -m policy.main  (run hourly; idempotent)."""

import json

from policy.classifier import CATEGORY_ID, PolicyClusterClassifier
from policy.group_sync import PolicyGroupSyncService
from policy.mapping import PolicyMappingService
from policy.repositories import (
    ClusterReadRepository,
    GovItemRepository,
    NewsArticleRepository,
    PolicyBriefRepository,
    PolicyLinkRepository,
    PolicyMappingRepository,
    PolicyStateRepository,
    ensure_indexes,
)
from policy.services import PolicyIntakeService, PolicyLinkService


def run_once(db, gov_clusters: bool = False) -> dict:
    ensure_indexes(db)
    briefs = PolicyBriefRepository(db)
    intake = PolicyIntakeService(GovItemRepository(db), briefs)
    linker = PolicyLinkService(briefs, PolicyLinkRepository(db), NewsArticleRepository(db), PolicyStateRepository(db))
    # Intake first so newly issued documents are tracked before linking.
    links = PolicyLinkRepository(db)
    result = {"intake": intake.run(), "links": _link_until_caught_up(linker)}
    # Composition root: the one place policy meets the story pipeline.
    from services.policy_group_adapter import PolicyCategoryAdapter, PolicyClusterGroupAdapter

    categories = PolicyCategoryAdapter(db, CATEGORY_ID)
    if gov_clusters:
        # Gov documents become their own clusters (with news attached); the
        # older per-document cluster groups would duplicate them, so they are off.
        from policy.gov_clusters import GovClusterService
        from services.gov_cluster_adapter import GovClusterAdapter

        result["gov_clusters"] = GovClusterService(GovClusterAdapter(db)).run()
    else:
        result["groups"] = PolicyGroupSyncService(briefs, links, PolicyClusterGroupAdapter(db), categories).run()
    result["classified"] = PolicyClusterClassifier(
        ClusterReadRepository(db), links, briefs, categories, PolicyStateRepository(db)
    ).run()
    # Last: the mapping reflects the groups and categories decided above.
    result["mapping"] = PolicyMappingService(
        links, briefs, ClusterReadRepository(db), categories, PolicyMappingRepository(db)
    ).run()
    return result


def _link_until_caught_up(linker: PolicyLinkService, max_batches: int = 40) -> dict:
    total = {"scanned": 0, "linked": 0, "resolved": 0}
    for _ in range(max_batches):
        result = linker.run()
        for key in total:
            total[key] += result[key]
        if result["scanned"] < linker.BATCH:
            break
    return total


if __name__ == "__main__":
    from settings import db as settings_db

    print(json.dumps(run_once(settings_db.get_db("core")), ensure_ascii=False))
