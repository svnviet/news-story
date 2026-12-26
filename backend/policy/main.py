"""One policy cycle: python -m policy.main  (run hourly; idempotent)."""

import json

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

CATEGORY_ID = "chinh-sach"


def run_once(db, gov_clusters: bool = False) -> dict:
    ensure_indexes(db)
    briefs = PolicyBriefRepository(db)
    intake = PolicyIntakeService(GovItemRepository(db), briefs)
    linker = PolicyLinkService(briefs, PolicyLinkRepository(db), NewsArticleRepository(db), PolicyStateRepository(db))
    # Intake first so newly issued documents are tracked before linking.
    links = PolicyLinkRepository(db)
    result = {"intake": intake.run(), "links": _link_until_caught_up(linker)}
    # Composition root: the one place policy meets the story pipeline.
    # The "Chính sách" category now holds only gov clusters (policy/gov_clusters.py,
    # built by the pipeline's gov stage), each with its related news attached as
    # members. This cycle no longer files single RSS clusters by keyword and no
    # longer builds per-document news groups -- they duplicated the gov cluster.
    from services.policy_group_adapter import PolicyCategoryAdapter

    categories = PolicyCategoryAdapter(db, CATEGORY_ID)
    # Last: the mapping reflects the gov clusters' categories.
    result["mapping"] = PolicyMappingService(
        links, briefs, ClusterReadRepository(db), categories, PolicyMappingRepository(db)
    ).run()
    return result


def _link_until_caught_up(linker: PolicyLinkService, max_batches: int = 40) -> dict:
    total = {"scanned": 0, "linked": 0, "resolved": 0, "backfilled": 0}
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
