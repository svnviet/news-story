"""One-off: build case + case_links for recent legal-category seeds.

Writes to `cases`, `case_links` and sets `story_clusters.case_id` (and the
dossier in `case_dossiers`) -- the same writes LegalCaseDossierWorker makes on
its tick. Dry run by default; pass --apply to write.

    python backfill_case_links.py [--apply] [--limit 50]
"""

import argparse

from pipeline.legal_case.case_registry import CaseRegistry
from pipeline.legal_case.related_finder import LegalCaseRelatedFinder
from repositories import (
    CaseLinkRepository,
    CaseRepository,
    ClusterRepository,
    MembershipRepository,
    ensure_indexes,
)
from settings.config import LEGAL_CASE_CATEGORIES
from settings.db import get_db


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--apply", action="store_true")
    parser.add_argument("--limit", type=int, default=50)
    args = parser.parse_args()

    db = get_db()
    clusters = ClusterRepository(db)
    finder = LegalCaseRelatedFinder(clusters)
    if args.apply:
        ensure_indexes(db)
        registry = CaseRegistry(
            CaseRepository(db), CaseLinkRepository(db), clusters, MembershipRepository(db)
        )
    seeds = clusters.list(
        query={
            "status": {"$in": ["developing", "active"]},
            "category_id": {"$in": list(LEGAL_CASE_CATEGORIES)},
            "is_group": {"$ne": True},
        },
        limit=args.limit,
        sort=[("trend.score", -1), ("last_activity_at", -1)],
    )
    for seed in seeds:
        found = finder.find_links(seed)
        strong = sum(l["confidence"] == "strong" for l in found["links"])
        print(
            f"{seed['cluster_id']} strong={strong} weak={len(found['links']) - strong} "
            f"reason={found['reason']} | {seed.get('canonical_title', '')[:70]}"
        )
        if args.apply:
            registry.register(seed, found)


if __name__ == "__main__":
    main()
