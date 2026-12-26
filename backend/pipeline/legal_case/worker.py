"""Keeps a case dossier (dossier_builder.py) for each recent legal-category
cluster. Not scheduled on its own: GroupProposalWorker.run() calls it as
one more job of its tick (services/group_proposal_worker_loop.py), so
dossiers refresh on the same interval that gathers/groups clusters."""

import logging
from datetime import datetime, timedelta, timezone

from settings.config import (
    LEGAL_CASE_CATEGORIES,
    LEGAL_CASE_MAX_SEEDS_PER_TICK,
    LEGAL_CASE_REBUILD_MIN_MINUTES,
)

log = logging.getLogger("story_api.legal_case_worker")


def _utc(moment: datetime) -> datetime:
    """Mongo returns naive UTC datetimes; callers may pass aware ones."""
    return moment.replace(tzinfo=timezone.utc) if moment.tzinfo is None else moment


class LegalCaseDossierWorker:
    def __init__(
        self,
        clusters,
        dossiers,
        builder,
        *,
        categories=LEGAL_CASE_CATEGORIES,
        max_seeds=LEGAL_CASE_MAX_SEEDS_PER_TICK,
        rebuild_min_minutes=LEGAL_CASE_REBUILD_MIN_MINUTES,
    ):
        self.clusters = clusters
        self.dossiers = dossiers
        self.builder = builder
        self.categories = list(categories)
        self.max_seeds = max_seeds
        self.rebuild_min = timedelta(minutes=rebuild_min_minutes)

    def run(self, now: datetime | None = None) -> dict:
        now = now or datetime.now(timezone.utc)
        counters = {"built": 0, "skipped": 0, "ready": 0, "errors": 0}
        if not self.categories:
            return counters
        seeds = self.clusters.list(
            query={
                "status": {"$in": ["developing", "active"]},
                "category_id": {"$in": self.categories},
                "is_group": {"$ne": True},
                "clustering.review_required": {"$ne": True},
            },
            limit=self.max_seeds * 3,
            sort=[("trend.score", -1), ("last_activity_at", -1)],
        )
        for seed in seeds:
            if counters["built"] >= self.max_seeds:
                break
            if self._is_current(seed, now):
                counters["skipped"] += 1
                continue
            try:
                dossier = self.builder.build(seed, now=now)
                self.dossiers.save(dossier)
            except Exception:
                counters["errors"] += 1
                log.warning(
                    "legal_case_worker: build failed for seed=%s",
                    seed["cluster_id"],
                    exc_info=True,
                )
                continue
            counters["built"] += 1
            if dossier["ready"]:
                counters["ready"] += 1
        return counters

    def _is_current(self, seed: dict, now: datetime) -> bool:
        """Skip a seed that already sits inside another seed's dossier (the
        same case, found from its higher-trend sibling earlier in this
        ordering), or whose own dossier saw no new activity / was rebuilt
        less than `rebuild_min` ago."""
        if self.dossiers.find_covering(seed["cluster_id"]):
            return True
        own = self.dossiers.get(seed["cluster_id"])
        if not own:
            return False
        if _utc(now) - _utc(own["built_at"]) < self.rebuild_min:
            return True
        return own.get("seed_last_activity_at") == seed.get("last_activity_at")
