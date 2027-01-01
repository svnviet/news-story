"""Merge pass: clusters compared with clusters.

Live clustering only compares a new article with the clusters that exist, so two clusters of one story
born apart stay apart. This pass links them with the same rule (``link_evidence``): the compared members
of two clusters, and ``LINK_SHARE`` of their pairs linked. A merged group is judged as a whole before
it takes another cluster, so a chain A-B-C does not pull A and C together.

Dry run by default. ``--apply`` merges and records every move in ``cluster_merge_runs``;
``--undo RUN_ID`` puts the articles back.

    python -m pipeline.clustering.merge_pass --hours 96 --report plan.jsonl
"""

import argparse
import json
import uuid
from collections import Counter, defaultdict
from datetime import datetime, timedelta, timezone

from job_worker import enqueue_latest
from repositories import ClusterRepository, MembershipRepository, SourceItemRepository
from repositories.cluster_merge_repository import ClusterMergeRepository
from settings.config import LINK_SHARE, MERGE_MAX_GAP_HOURS, MERGE_RARE_TOKEN_MAX

from . import link_evidence
from .cluster_service import ClusterService


class ClusterMergeService:
    def __init__(self, db, cluster_service=None):
        self.db = db
        self.repo = ClusterMergeRepository(db)
        self.cluster_service = cluster_service or ClusterService(
            SourceItemRepository(db), ClusterRepository(db), MembershipRepository(db))
        self._links: dict = {}

    # -- plan (reads only) -------------------------------------------------

    def load(self, since) -> dict:
        """{cluster_id: {"members": [(item, keys)], "size", "protected", ...}}"""
        clusters = {c["cluster_id"]: c for c in self.repo.window(since)}
        members = self.repo.members(clusters)
        protected = self.repo.protected(clusters)
        service, loaded = self.cluster_service, {}
        for cluster_id, rows in members.items():
            cluster = clusters[cluster_id]
            compared = []
            for row in service._comparison_members(cluster, rows):
                raw = {k: v for k, v in row.items() if k not in ("snapshot", "similarity_score")}
                raw["content_text"] = raw.get("content_text") or service.snapshots.clean_text(row["snapshot"])
                item = service.enrich(raw)
                compared.append((item, link_evidence.article_keys(item, service.normalizer)))
            loaded[cluster_id] = {
                "members": compared, "size": len(rows), "status": cluster.get("status"),
                "title": cluster.get("canonical_title", ""),
                "protected": cluster_id in protected or bool(cluster.get("folded_into_group_id")),
            }
        return loaded

    @staticmethod
    def candidate_pairs(clusters: dict) -> set:
        """Cluster pairs worth comparing: a shared rare name, a copied sentence or two rare title words."""
        names, words = defaultdict(set), defaultdict(set)
        for cluster_id, cluster in clusters.items():
            for item, keys in cluster["members"]:
                for key in link_evidence.search_keys(keys):
                    names[key].add(cluster_id)
                for token in (item.title_enriched.important_tokens if item.title_enriched else []):
                    words[token.casefold()].add(cluster_id)
        pairs, shared = set(), Counter()
        for found in names.values():
            if len(found) <= MERGE_RARE_TOKEN_MAX:
                ordered = sorted(found)
                pairs.update((a, b) for i, a in enumerate(ordered) for b in ordered[i + 1:])
        for found in words.values():
            if len(found) <= MERGE_RARE_TOKEN_MAX:
                ordered = sorted(found)
                shared.update((a, b) for i, a in enumerate(ordered) for b in ordered[i + 1:])
        return pairs | {pair for pair, count in shared.items() if count >= 2}

    def _pair(self, left, right) -> tuple:
        """(linked, contradicted, title similarity) of two loaded articles."""
        (x, kx), (y, ky) = left, right
        key = (x.id, y.id) if str(x.id) < str(y.id) else (y.id, x.id)
        found = self._links.get(key)
        if found is None:
            result = self.cluster_service.similarity.calculate(x, y)
            reasons = self.cluster_service._link_reasons(kx, ky, result)
            found = self._links[key] = (
                bool(reasons), bool(result.contradictions), result.title_tfidf_similarity)
        return found

    def evidence(self, left: list, right: list) -> dict:
        """What joins two member lists; pairs further apart than the window do not count as linked."""
        linked = contradicted = 0
        titles = []
        for a in left:
            for b in right:
                is_linked, is_contradicted, title = self._pair(a, b)
                near = abs((a[0].published_at - b[0].published_at).total_seconds()) <= MERGE_MAX_GAP_HOURS * 3600
                linked += is_linked and near
                contradicted += is_contradicted
                titles.append(title)
        total = len(titles)
        return {"share": round(linked / total, 3), "contradicted": round(contradicted / total, 3),
                "best_title": round(max(titles), 3), "mean_title": round(sum(titles) / total, 3)}

    @staticmethod
    def accept(evidence: dict) -> bool:
        return evidence["share"] >= LINK_SHARE and not evidence["contradicted"]

    def plan(self, clusters: dict) -> list[dict]:
        """[{"target": id, "sources": [ids], "evidence": {source: ...}}], strongest links first."""
        proposals = []
        for a, b in self.candidate_pairs(clusters):
            found = self.evidence(clusters[a]["members"], clusters[b]["members"])
            if self.accept(found):
                proposals.append((found["share"], found["mean_title"], a, b))
        group_of, groups, evidence_of = {}, {}, {}
        for _, _, a, b in sorted(proposals, reverse=True):
            left = groups.setdefault(group_of.setdefault(a, a), [a])
            right = groups.setdefault(group_of.setdefault(b, b), [b])
            if left is right:
                continue
            # a cluster with work built on it never moves, so a group holds at most one
            if sum(clusters[c]["protected"] for c in left + right) > 1:
                continue
            found = self.evidence(
                [m for c in left for m in clusters[c]["members"]],
                [m for c in right for m in clusters[c]["members"]])
            if not self.accept(found):
                continue
            key, gone = group_of[a], group_of[b]
            for cluster_id in right:
                group_of[cluster_id] = key
                evidence_of[cluster_id] = found
            left.extend(right)
            evidence_of.setdefault(a, found)
            del groups[gone]
        plans = []
        for group in groups.values():
            if len(group) < 2:
                continue
            target = max(group, key=lambda c: (clusters[c]["protected"], clusters[c]["size"], c))
            sources = [c for c in group if c != target]
            plans.append({"target": target, "sources": sources,
                          "evidence": {c: evidence_of.get(c) for c in sources}})
        return plans

    # -- writes ------------------------------------------------------------

    def apply(self, plans: list[dict], clusters: dict) -> str:
        run_id = f"cluster-merge-{uuid.uuid4()}"
        service = self.cluster_service
        for plan in plans:
            target = service.clusters.get(plan["target"])
            if not target or target.get("status") == "merged":
                continue
            for source in plan["sources"]:
                current = service.clusters.get(source)
                if not current or current.get("status") == "merged":
                    continue
                item_ids = [m["source_item_id"] for m in service.memberships.list_for_cluster(source)]
                self.repo.record(run_id, source, plan["target"], item_ids, current.get("status"))
                service.merge_clusters(source, plan["target"])
            self._verify(plan["target"], run_id)
        return run_id

    def undo(self, run_id: str) -> int:
        records = self.repo.to_undo(run_id)
        for record in records:
            self.repo.undo_one(record)
            for cluster_id in (record["source_cluster_id"], record["target_cluster_id"]):
                self.cluster_service.recalculate_cluster_metadata(cluster_id)
                self._verify(cluster_id, run_id)
        return len(records)

    def _verify(self, cluster_id, run_id):
        enqueue_latest(self.db.verification_jobs, {"cluster_id": cluster_id},
                       {"trigger": "cluster_merge", "merge_run_id": run_id})


def main():
    from repositories import EntityDictionaryRepository
    from services import knowledge_bridge
    from settings.db import get_db

    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--hours", type=float, default=96)
    parser.add_argument("--apply", action="store_true", help="merge; without it nothing is written")
    parser.add_argument("--undo", metavar="RUN_ID")
    parser.add_argument("--report", help="write the plan as JSONL (holds titles: keep it outside the repo)")
    args = parser.parse_args()
    db = get_db("core")
    knowledge_bridge.connect(EntityDictionaryRepository(db))
    service = ClusterMergeService(db)
    if args.undo:
        print(f"undone {service.undo(args.undo)} merge(s)")
        return
    if link_evidence.common_names() is None:
        raise SystemExit("common names not loaded (KIE): names would be no evidence, not merging")
    clusters = service.load(datetime.now(timezone.utc) - timedelta(hours=args.hours))
    plans = service.plan(clusters)
    if args.report:
        with open(args.report, "w", encoding="utf-8") as fh:
            for plan in plans:
                fh.write(json.dumps({**plan, "titles": {
                    c: clusters[c]["title"] for c in [plan["target"], *plan["sources"]]}},
                    ensure_ascii=False) + "\n")
    print(json.dumps({
        "mode": "apply" if args.apply else "dry-run", "clusters": len(clusters), "groups": len(plans),
        "clusters_merged_away": sum(len(p["sources"]) for p in plans)}))
    if args.apply:
        print("run id (for --undo):", service.apply(plans, clusters))


if __name__ == "__main__":
    main()
