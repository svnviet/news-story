import re
import uuid
from collections import Counter
from datetime import datetime, timedelta, timezone

from domain.source_item import SourceItem
from pipeline.images import ClusterImageCollector, ImageProbe
from pipeline.preprocessing import VietnameseKeywordExtractor, VietnameseNormalizer
from pipeline.trending.google_trend_matcher import GoogleTrendMatcher
from pipeline.trending.trend_calculator import TrendCalculator
from pipeline.trending.trend_service import TrendService
from repositories import ClusterImageRepository
from services.content_intelligence import ContentTypeDetector, SyndicationDetector
from services.snapshot_service import SnapshotService
from settings.config import (
    IMAGE_PROBE_ENABLED,
    IMAGE_PROBE_WORKERS,
    AUTO_MERGE_THRESHOLD,
    CLUSTER_COHESION_THRESHOLD,
    CLUSTER_INACTIVITY_HOURS,
    CLUSTER_SIZE_RAMP_INITIAL_STEP,
    FACT_BAR_MARGIN,
    FACT_BAR_MAX,
    FACT_BAR_START_COUNT,
    FACT_CORE_MIN_MEMBERS,
    NEAR_DUPLICATE_TITLE,
    CLUSTER_SIZE_RAMP_MAX,
    CLUSTER_SIZE_RAMP_START_COUNT,
    CLUSTER_SIZE_RAMP_STEP,
)
from settings.exceptions import ClusterNotFound, SourceItemNotFound

from . import link_evidence
from .candidate_finder import CandidateFinder
from .similarity_calculator import SimilarityCalculator

# _select_representative(): how far below the best average-similarity score
# a member can be and still be treated as "equally central" for purposes of
# picking canonical_title by recency instead of by similarity alone.
REPRESENTATIVE_SIMILARITY_TOLERANCE = 0.05


class ClusterService:
    def __init__(
        self,
        sources,
        clusters,
        memberships,
        content_types=None,
        syndication=None,
        trend_service=None,
        images=None,
        clustering_feedback=None,
    ):
        self.sources, self.clusters, self.memberships = sources, clusters, memberships
        self.normalizer, self.similarity = (
            VietnameseNormalizer(),
            SimilarityCalculator(),
        )
        self.keyword_extractor = VietnameseKeywordExtractor(top_n=8)
        self.candidates = CandidateFinder(clusters)
        self._keys_by_item: dict = {}
        db = sources.collection.database
        self.snapshots = SnapshotService(db)
        self.content_types = content_types or ContentTypeDetector()
        self.syndication = syndication or SyndicationDetector()
        self.trend_service = trend_service or TrendService(
            clusters, memberships, TrendCalculator()
        )
        self.google_trends = GoogleTrendMatcher(db)
        self.images = images or ClusterImageCollector(
            db,
            ClusterImageRepository(db),
            probe=ImageProbe(max_workers=IMAGE_PROBE_WORKERS)
            if IMAGE_PROBE_ENABLED
            else None,
        )
        # Optional: when set, manual add/remove membership actions log a
        # labeled pair per remaining cluster member to a separate ML-training
        # database (repositories/clustering_feedback_repository.py). None by
        # default so existing callers/tests that don't pass one are unaffected.
        self.clustering_feedback = clustering_feedback

    def enrich(self, raw: dict) -> SourceItem:
        payload = dict(raw)
        payload["content_text"] = payload.get(
            "content_text"
        ) or self.snapshots.clean_text(self.snapshots.get(payload))
        item = SourceItem.model_validate(payload)
        item.title_enriched = self.normalizer.normalize(item.title_raw)
        item.summary_enriched = self.normalizer.normalize(item.summary_raw)
        return item

    def _keys(self, item: SourceItem):
        found = self._keys_by_item.get(item.id)
        if found is None:
            if len(self._keys_by_item) >= 5000:
                self._keys_by_item.clear()
            found = self._keys_by_item[item.id] = link_evidence.article_keys(item, self.normalizer)
        return found

    @staticmethod
    def _link_reasons(left, right, result) -> list[str]:
        """Shared sentences or rare names; or the headline of the same article published again.
        Two different matches, amounts or actions are never one story."""
        if result.contradictions:
            return []
        reasons = link_evidence.link(left, right)
        if result.auto_merge_eligible and result.title_tfidf_similarity >= NEAR_DUPLICATE_TITLE:
            reasons.append("SAME_HEADLINE")
        return reasons

    def process_source_item(self, source_item_id) -> dict:
        existing = self.memberships.get_active_for_item(source_item_id)
        if existing:
            # news-collection may reclassify an already-clustered article
            # without changing its membership. Refresh aggregate metadata so
            # the cluster follows the source-of-truth category.
            self.recalculate_cluster_metadata(existing["cluster_id"])
            return {
                "cluster_id": existing["cluster_id"],
                "cluster_action": "joined",
                "similarity_score": existing["similarity_score"],
                "idempotent": True,
            }
        raw = self.sources.get(source_item_id)
        if not raw:
            raise SourceItemNotFound(str(source_item_id))
        item = self.enrich(raw)

        # No review queue: a match short of the merge bar (or without enough
        # evidence) simply starts its own cluster. Nothing is flagged; the
        # rematch layer (rematch.py) can merge it later with better candidates.
        # Clustering is organic-similarity-only (title/entity/time/content,
        # see find_matching_cluster/similarity_calculator.py) -- a shared
        # trending search keyword is popularity, not evidence two articles
        # describe the same event ("tiết kiệm" matches lãi suất/mua vàng/trả
        # nợ mua nhà clusters alike). This used to blend
        # (1-GOOGLE_TRENDS_WEIGHT)*organic + GOOGLE_TRENDS_WEIGHT*trend_score
        # into the merge decision itself, which could push two
        # only-loosely-related articles over the merge bar just because
        # both matched the same trend. Google Trends still boosts
        # ranking (trend_calculator.py blends it into trend.score
        # separately), still supplies keywords/tags at upload and the
        # review UI (record() below) -- just never decides cluster
        # membership.
        match = self.find_matching_cluster(item)
        if match and match["auto_merge_eligible"]:
            self.add_item_to_cluster(
                match["cluster_id"], item, match["score"], "automatic", match
            )
            action, cluster_id = "joined", match["cluster_id"]
        else:
            cluster = self.create_cluster(item)
            action, cluster_id = "created", cluster["cluster_id"]
        self.recalculate_cluster_metadata(cluster_id)
        trend_match = self.google_trends.best_trend(item)
        if trend_match:
            self.google_trends.record(trend_match, cluster_id, item.id, self.clusters)
            self.sources.add_trend_keyword(item.id, trend_match["trend"]["keyword"])
        return {
            "cluster_id": cluster_id,
            "cluster_action": action,
            "similarity_score": match["score"] if match else 0.0,
            "mapping_evidence": match,
            "idempotent": False,
        }

    def find_matching_cluster(
        self,
        item: SourceItem,
        cluster_id=None,
        exclude_cluster_ids=(),
        include_later=False,
    ):
        best = None
        item_keys = self._keys(item)
        candidates = (
            [self.clusters.get(cluster_id)]
            if cluster_id
            else self.candidates.find(item, exclude_cluster_ids, include_later,
                                      keys=link_evidence.search_keys(item_keys))
        )
        for cluster in (candidate for candidate in candidates if candidate):
            members = self.memberships.list_for_cluster(
                cluster["cluster_id"], include_items=True
            )
            comparison_members = self._comparison_members(cluster, members)
            results, linked_reasons = [], []
            for member in comparison_members:
                if not member.get("title_raw"):
                    continue
                other = self.enrich(member)
                result = self.similarity.calculate(item, other)
                # two different matches, amounts or actions are never one story
                reasons = self._link_reasons(item_keys, self._keys(other), result)
                linked_reasons.append(reasons)
                results.append(
                    {
                        "source_item_id": member["_id"],
                        "is_representative": member["_id"]
                        == cluster.get("representative_item_id"),
                        **result.model_dump(),
                        "link_reasons": reasons,
                    }
                )
            if not results:
                continue
            scores = [result["score"] for result in results]
            representative = next(
                (result for result in results if result["is_representative"]),
                results[0],
            )
            linked = sum(bool(reasons) for reasons in linked_reasons)
            joins = link_evidence.enough(linked, len(results))
            share = linked / len(results)
            candidate = {
                "cluster_id": cluster["cluster_id"],
                # ranks clusters that both qualify; it no longer decides
                "score": round(
                    0.45 * max(scores)
                    + 0.30 * representative["score"]
                    + 0.25 * (sum(scores) / len(scores)),
                    4,
                ),
                "member_count": len(members),
                "linked_share": round(share, 4),
                "auto_merge_eligible": joins,
                "cohesion": {
                    "passed": joins,
                    "comparison_count": len(results),
                    "eligible_count": linked,
                    "average_similarity": round(sum(scores) / len(scores), 4),
                    "minimum_similarity": round(min(scores), 4),
                    "maximum_similarity": round(max(scores), 4),
                },
                "member_comparisons": results,
                "cross_category": bool(cluster.get("_cross_category")),
                "reason_codes": sorted({code for reasons in linked_reasons for code in reasons}),
                "contradictions": sorted(
                    {code for result in results for code in result["contradictions"]}
                ),
            }
            rank = (candidate["auto_merge_eligible"], candidate["linked_share"], candidate["score"])
            if not best or rank > (best["auto_merge_eligible"], best["linked_share"], best["score"]):
                best = candidate
        return best

    @staticmethod
    def _comparison_members(cluster: dict, members: list[dict]) -> list[dict]:
        if not members:
            return []
        representative_id = cluster.get("representative_item_id")
        representative = next(
            (member for member in members if member["_id"] == representative_id), None
        )
        recent = sorted(
            members,
            key=lambda member: (
                member["published_at"].timestamp() if member.get("published_at") else 0
            ),
            reverse=True,
        )[:3]
        strongest = sorted(
            members, key=lambda member: member.get("similarity_score", 0), reverse=True
        )[:2]
        selected = ([representative] if representative else []) + recent + strongest
        return list({member["_id"]: member for member in selected if member}.values())

    def create_cluster(self, item: SourceItem, assignment_status="automatic"):
        now = datetime.now(timezone.utc)
        entities = item.title_enriched.entities
        cluster = {
            "cluster_id": str(uuid.uuid4()),
            "canonical_title": item.title_raw,
            "category_id": item.category_id,
            "status": "developing",
            "source_count": 1,
            "source_ids": [item.source_id],
            "article_count": 1,
            "representative_item_id": item.id,
            "entities": {
                "people": entities.people,
                "organizations": entities.organizations,
                "locations": entities.locations,
            },
            "keywords": item.title_enriched.important_tokens,
            "candidate_tokens": item.title_enriched.important_tokens,
            "candidate_keys": link_evidence.search_keys(self._keys(item)),
            "first_published_at": item.published_at,
            "last_activity_at": item.published_at,
            # When the article itself was published vs. when it joined this
            # cluster are different things -- a recompute or delayed
            # clustering pass can add an older article well after the
            # cluster was seeded. recalculate_cluster_metadata() (called
            # right after this, from process_source_item) overwrites these
            # with the real membership.assigned_at range; set here only so
            # the field is never missing in the brief window before that.
            "first_added_at": now,
            "last_added_at": now,
            "trend": {"score": 0, "level": "normal", "score_version": "trend-v1"},
            "created_at": now,
            "updated_at": now,
        }
        self.clusters.create(cluster)
        self.add_item_to_cluster(cluster["cluster_id"], item, 1.0, assignment_status)
        return cluster

    def add_item_to_cluster(
        self, cluster_id, item, score=1.0, status="automatic", evidence=None
    ):
        if not self.clusters.get(cluster_id):
            raise ClusterNotFound(cluster_id)
        if not isinstance(item, SourceItem):
            item = self.enrich(self.sources.get(item))
        return self.memberships.add(
            {
                "cluster_id": cluster_id,
                "source_item_id": item.id,
                "source_id": item.source_id,
                "similarity_score": score,
                "assignment_method": "cluster-evidence-v3",
                "assignment_status": status,
                "assignment_version": "cluster-evidence-v3",
                "reason_codes": (evidence or {}).get("reason_codes", ["CLUSTER_SEED"]),
                "contradictions": (evidence or {}).get("contradictions", []),
                "cohesion": (evidence or {}).get("cohesion"),
                "member_comparisons": (evidence or {}).get("member_comparisons", []),
                "google_trends_evidence": (
                    {
                        "organic_score": evidence.get("organic_score"),
                        "google_match_score": evidence.get("google_trends_score"),
                        "weight": GOOGLE_TRENDS_WEIGHT,
                        "combined_score": score,
                    }
                    if evidence and "GOOGLE_TREND_MATCH" in evidence.get("reason_codes", [])
                    else None
                ),
                "active": True,
                "assigned_at": datetime.now(timezone.utc),
                "removed_at": None,
            }
        )

    def recalculate_cluster_metadata(self, cluster_id):
        members = self.memberships.list_for_cluster(cluster_id, include_items=True)
        if not members:
            return self.clusters.get(cluster_id)
        entities = {
            key: list(
                dict.fromkeys(
                    value
                    for m in members
                    for value in self.normalizer.normalize(
                        self._entity_text(m)
                    ).entities.model_dump()[key]
                )
            )
            for key in ("people", "organizations", "locations")
        }
        keyword_text = ". ".join(
            m.get("title_raw", "") for m in members if m.get("title_raw")
        )
        keywords = self.keyword_extractor.extract(keyword_text)
        candidate_tokens = [
            token
            for member in members
            for token in self.normalizer.normalize(
                member.get("title_raw", "")
            ).important_tokens
        ]
        representative, cluster_cohesion = self._select_representative(members)
        times = [m["published_at"] for m in members]
        added_times = [m["assigned_at"] for m in members]
        categories = [
            m.get("category_id")
            for m in members
            if m.get("category_id")
            and m.get("category_id") != "chua-xac-dinh"
        ]
        category_id = Counter(categories).most_common(1)[0][0] if categories else None
        return self.clusters.update(
            cluster_id,
            {
                "article_count": len(members),
                "source_count": len({m["source_id"] for m in members}),
                "source_ids": sorted({m["source_id"] for m in members}),
                "category_id": category_id,
                "canonical_title": representative.get("title_raw", ""),
                "representative_item_id": representative["_id"],
                "clustering": {
                    "version": "cluster-evidence-v3",
                    "cohesion": cluster_cohesion,
                    "last_recomputed_at": datetime.now(timezone.utc),
                },
                "entities": entities,
                "keywords": keywords,
                "candidate_tokens": sorted(set(candidate_tokens)),
                "candidate_keys": sorted({
                    key for member in members if member.get("title_raw")
                    for key in link_evidence.search_keys(self._keys(self.enrich(member)))
                }),
                "first_published_at": min(times),
                "last_activity_at": max(times),
                # first_added_at/last_added_at: when the earliest/latest
                # member actually *joined* this cluster (membership.assigned_at),
                # not when its article was published. last_added_at is the
                # freshness signal -- whether a cluster still counts as "new"
                # is decided by when a member was last added to it, not by
                # article publish time (which a late-clustered old article
                # would otherwise skew).
                "first_added_at": min(added_times),
                "last_added_at": max(added_times),
                "updated_at": datetime.now(timezone.utc),
            },
        )

    def _select_representative(self, members: list[dict]) -> tuple[dict, dict]:
        if len(members) == 1:
            return members[0], {
                "average_pair_similarity": 1.0,
                "minimum_pair_similarity": 1.0,
            }
        enriched = {member["_id"]: self.enrich(member) for member in members}
        scores = {member["_id"]: [] for member in members}
        all_scores = []
        for index, left in enumerate(members):
            for right in members[index + 1 :]:
                score = self.similarity.calculate(
                    enriched[left["_id"]], enriched[right["_id"]]
                ).score
                scores[left["_id"]].append(score)
                scores[right["_id"]].append(score)
                all_scores.append(score)
        avg_similarity = {
            member["_id"]: sum(scores[member["_id"]]) / max(1, len(scores[member["_id"]]))
            for member in members
        }
        # A developing story (predictions -> in-progress update -> final
        # result) has every update phrased differently from the others, so
        # the *most average-sounding* member -- an early or mid-progress
        # update that happens to echo the others' phrasing most closely --
        # can beat the final, most newsworthy update on pure similarity,
        # leaving canonical_title stuck on stale information (e.g. "vào top
        # 20" instead of the final "Top 6"). Among members that are all
        # still close enough to the cluster centroid to genuinely belong
        # (within REPRESENTATIVE_SIMILARITY_TOLERANCE of the best score),
        # prefer the most recently published one instead of the most
        # "average" one.
        best_similarity = max(avg_similarity.values())
        candidates = [
            member
            for member in members
            if avg_similarity[member["_id"]]
            >= best_similarity - REPRESENTATIVE_SIMILARITY_TOLERANCE
        ]
        representative = max(
            candidates,
            key=lambda member: (
                member["published_at"] or datetime.min.replace(tzinfo=timezone.utc),
                avg_similarity[member["_id"]],
                self._representative_quality(member),
            ),
        )
        return representative, {
            "average_pair_similarity": round(sum(all_scores) / len(all_scores), 4),
            "minimum_pair_similarity": round(min(all_scores), 4),
        }

    @staticmethod
    def _size_scaled_merge_threshold(member_count: int) -> float:
        """AUTO_MERGE_THRESHOLD, raised for large clusters -- see the
        CLUSTER_SIZE_RAMP_* comment in settings/config.py. member_count is
        the size the cluster would have *after* adding the member under
        consideration (or, in evaluate_cluster, its current final size)."""
        if member_count < CLUSTER_SIZE_RAMP_START_COUNT:
            return AUTO_MERGE_THRESHOLD
        steps_beyond_start = member_count - CLUSTER_SIZE_RAMP_START_COUNT
        bump = CLUSTER_SIZE_RAMP_INITIAL_STEP + CLUSTER_SIZE_RAMP_STEP * steps_beyond_start
        return round(min(AUTO_MERGE_THRESHOLD + bump, CLUSTER_SIZE_RAMP_MAX), 4)

    @staticmethod
    def _fact_bar(member_count: int, merge_threshold: float) -> float:
        """The score a member's best partner needs for its facts to count."""
        if member_count < FACT_BAR_START_COUNT:
            return merge_threshold
        return round(min(merge_threshold + FACT_BAR_MARGIN, max(FACT_BAR_MAX, merge_threshold)), 4)

    @staticmethod
    def select_fact_members(best: dict, member_count: int, merge_threshold: float) -> tuple[list, float, bool]:
        """(ids whose facts are switched off, the bar used, whether a core is left).

        Tries the raised fact bar first; if that leaves fewer than
        FACT_CORE_MIN_MEMBERS enabled it falls back to the plain merge bar, so a
        raised bar never empties a cluster the merge bar would keep. A cluster
        under FACT_CORE_MIN_MEMBERS + 1 members only needs two members that
        support each other; a single article is its own core."""
        if member_count <= 1:
            return [], merge_threshold, True
        small = member_count < FACT_CORE_MIN_MEMBERS + 1
        needed = 2 if small else FACT_CORE_MIN_MEMBERS
        bars = (merge_threshold,) if small else (ClusterService._fact_bar(member_count, merge_threshold), merge_threshold)
        for bar in bars:
            disabled = [member_id for member_id, score in best.items() if score < bar]
            if member_count - len(disabled) >= needed:
                return disabled, bar, True
        disabled = [member_id for member_id, score in best.items() if score < merge_threshold]
        return disabled, merge_threshold, False

    def evaluate_cluster(self, cluster_id: str) -> dict:
        """Diagnostics for a cluster plus which members may contribute facts.

        `reason_codes` still say what looks weak (LOW_AVERAGE_COHESION,
        UNSUPPORTED_CLUSTER_MEMBERS) but nothing is blocked any more:
        `review_required` is always False. A member without a close partner is
        listed in `fact_disabled_source_item_ids` instead, and
        `fact_core_ok` says whether enough members are left to write facts."""
        members = self.memberships.list_for_cluster(cluster_id, include_items=True)
        if len(members) <= 1:
            return {
                "passed": True,
                "review_required": False,
                "member_count": len(members),
                "pair_count": 0,
                "average_pair_similarity": 1.0,
                "minimum_pair_similarity": 1.0,
                "unsupported_source_item_ids": [],
                "fact_disabled_source_item_ids": [],
                "fact_core_ok": True,
                "reason_codes": [],
            }
        enriched = {member["_id"]: self.enrich(member) for member in members}
        support = {member["_id"]: 0 for member in members}
        best = {member["_id"]: 0.0 for member in members}
        pair_scores, contradictions = [], set()
        merge_threshold = self._size_scaled_merge_threshold(len(members))
        for index, left in enumerate(members):
            for right in members[index + 1 :]:
                result = self.similarity.calculate(
                    enriched[left["_id"]], enriched[right["_id"]]
                )
                pair_scores.append(result.score)
                contradictions.update(result.contradictions)
                # a linked pair supports each other however differently the two are worded
                if not result.contradictions and link_evidence.link(
                        self._keys(enriched[left["_id"]]), self._keys(enriched[right["_id"]])):
                    for member_id in (left["_id"], right["_id"]):
                        best[member_id] = max(best[member_id], merge_threshold)
                        support[member_id] += 1
                if result.auto_merge_eligible:
                    best[left["_id"]] = max(best[left["_id"]], result.score)
                    best[right["_id"]] = max(best[right["_id"]], result.score)
                if result.auto_merge_eligible and result.score >= merge_threshold:
                    support[left["_id"]] += 1
                    support[right["_id"]] += 1
        average = sum(pair_scores) / len(pair_scores)
        unsupported = [
            str(source_item_id)
            for source_item_id, count in support.items()
            if count == 0
        ]
        reasons = []
        if average < CLUSTER_COHESION_THRESHOLD:
            reasons.append("LOW_AVERAGE_COHESION")
        if unsupported:
            reasons.append("UNSUPPORTED_CLUSTER_MEMBERS")
        disabled, fact_bar, core_ok = self.select_fact_members(best, len(members), merge_threshold)
        return {
            "passed": not reasons,
            "review_required": False,
            "member_count": len(members),
            "pair_count": len(pair_scores),
            "average_pair_similarity": round(average, 4),
            "minimum_pair_similarity": round(min(pair_scores), 4),
            "unsupported_source_item_ids": unsupported,
            "fact_disabled_source_item_ids": [str(member_id) for member_id in disabled],
            "fact_bar": round(fact_bar, 4),
            "fact_core_ok": core_ok,
            "contradictions_observed": sorted(contradictions),
            "reason_codes": reasons,
        }

    def verify_and_enrich(self, cluster_id: str, version: str | None = None) -> dict:
        """Detect content type/syndication for a cluster's members, persist
        it alongside the recomputed independent-source count and trend, and
        collect their images. Used by the durable VerificationWorker so
        verification writes are versioned consistently;
        `version` is only set by the worker path (VERIFICATION_VERSION)."""
        items = self.memberships.list_for_cluster(cluster_id, include_items=True)
        for item in items:
            item["snapshot_text"] = self.snapshots.clean_text(self.snapshots.get(item))
            item.update(
                self.content_types.detect(
                    item.get("title_raw", ""),
                    item["snapshot_text"] or item.get("summary_raw", ""),
                )
            )
        self.syndication.group(items)
        db = self.sources.collection.database
        for item in items:
            content_intelligence = {
                "content_type": item["content_type"],
                "trend_eligible": item["trend_eligible"],
                "markers": item["markers"],
                "syndication_group_id": item["syndication_group_id"],
            }
            if version:
                content_intelligence["version"] = version
            db.source_items.update_one(
                {"_id": item["_id"]},
                {
                    "$set": {
                        "syndication_group_id": item["syndication_group_id"],
                        "content_intelligence": content_intelligence,
                    }
                },
            )
        independent_count = len({item["syndication_group_id"] for item in items})
        trend_eligible = any(item["trend_eligible"] for item in items)
        cluster_changes = {
            "independent_source_count": independent_count,
            "content_type": "promotion" if not trend_eligible else "editorial_news",
            "trend_eligible": trend_eligible,
        }
        if version:
            cluster_changes["verification_version"] = version
        cluster = self.clusters.update(cluster_id, cluster_changes)
        trend = self.trend_service.recalculate(cluster_id)
        self.images.collect_for_cluster(cluster_id, items)
        return {
            "cluster": cluster,
            "items": items,
            "independent_source_count": independent_count,
            "trend": trend,
        }

    def _representative_quality(self, member: dict) -> tuple[int, int]:
        """Prefer an informative title as the cluster grows."""
        enriched = self.normalizer.normalize(member.get("title_raw", ""))
        entity_count = len(
            enriched.entities.people
            + enriched.entities.organizations
            + enriched.entities.locations
        )
        return (
            entity_count * 3 + len(set(enriched.important_tokens)),
            len(enriched.normalized),
        )

    @staticmethod
    def _entity_text(member: dict) -> str:
        summary = member.get("summary_raw", "")
        first_summary_sentence = (
            re.split(r"(?<=[.!?])\s+", summary, maxsplit=1)[0] if summary else ""
        )
        return " ".join(
            part
            for part in (member.get("title_raw", ""), first_summary_sentence)
            if part
        )

    def move_item_between_clusters(self, item_id, target_cluster_id):
        old = self.memberships.get_active_for_item(item_id)
        self.memberships.move(item_id, target_cluster_id)
        self._record_membership_feedback(
            target_cluster_id, item_id, label=True, action="manual-add"
        )
        if old:
            self.recalculate_cluster_metadata(old["cluster_id"])
        return self.recalculate_cluster_metadata(target_cluster_id)

    def remove_item_from_cluster(self, item_id, reason="manual-removed"):
        old = self.memberships.get_active_for_item(item_id)
        if not old:
            raise SourceItemNotFound(str(item_id))
        self._record_membership_feedback(
            old["cluster_id"], item_id, label=False, action="manual-remove"
        )
        self.memberships.remove(item_id, reason)
        return self.recalculate_cluster_metadata(old["cluster_id"])

    def _record_membership_feedback(self, cluster_id, item_id, label, action):
        """Log a labeled pair per remaining cluster member for future ML
        training (§ clustering_feedback_repository.py) -- purely additive,
        never reads back or influences AUTO_MERGE_THRESHOLD/CLUSTER_COHESION_THRESHOLD.
        No-op when no repository was injected (default)."""
        if not self.clustering_feedback:
            return
        item_id = str(item_id)
        members = [
            m
            for m in self.memberships.list_for_cluster(cluster_id, include_items=True)
            if str(m["source_item_id"]) != item_id
        ]
        item_raw = self.sources.get(item_id)
        if not members or not item_raw:
            return
        enriched_item = self.enrich(item_raw)
        pair_results = [
            (
                member["source_item_id"],
                self.similarity.calculate(enriched_item, self.enrich(member)),
            )
            for member in members
        ]
        self.clustering_feedback.record_pairs(
            cluster_id, item_id, pair_results, label, action
        )

    def merge_clusters(self, source_cluster_id, target_cluster_id):
        if source_cluster_id == target_cluster_id:
            return self.clusters.get(target_cluster_id)
        self.memberships.merge(source_cluster_id, target_cluster_id)
        self.clusters.update(
            source_cluster_id,
            {
                "status": "merged",
                "merged_into": target_cluster_id,
                "updated_at": datetime.now(timezone.utc),
            },
        )
        return self.recalculate_cluster_metadata(target_cluster_id)

    def close_inactive_clusters(self):
        # Staleness is judged by when a member was last *added* to the
        # cluster (last_added_at), not by that member's article publish
        # date (last_activity_at) -- a cluster a recompute pass just added
        # an old article to is not "inactive" just because that article's
        # own published_at is old.
        cutoff = datetime.now(timezone.utc) - timedelta(hours=CLUSTER_INACTIVITY_HOURS)
        return self.clusters.collection.update_many(
            {
                "status": {"$in": ["developing", "active"]},
                "last_added_at": {"$lt": cutoff},
            },
            {"$set": {"status": "closed"}},
        ).modified_count
