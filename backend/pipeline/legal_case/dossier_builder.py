"""Builds the case dossier for a seed cluster: related clusters (see
related_finder.py), their de-duplicated facts, each filed into case slots
(case_slots.py), and a per-slot coverage report that names the gaps.

Sentences that are not usable standalone facts (cut, markup, headlines --
see fact_quality.py) are dropped first and counted in `dropped`; the
remaining sentences get an `on_topic` flag (carries a case-specific token)
that selection can prefer but that never removes a fact."""

from datetime import datetime, timezone

from .case_slots import SLOTS, classify_fact
from .fact_consolidator import consolidate
from .fact_quality import TopicGate, structural_problem

DOSSIER_VERSION = 4


class CaseDossierBuilder:
    def __init__(self, finder, fact_sheets, clusters, registry):
        self.finder = finder
        self.fact_sheets = fact_sheets
        self.clusters = clusters
        self.registry = registry  # case_registry.CaseRegistry: files the links

    def build(self, seed: dict, now: datetime | None = None) -> dict:
        now = now or datetime.now(timezone.utc)
        found = self.finder.find_links(seed)
        # Files the case's clusters and articles in case_links; only STRONG
        # (or person-confirmed) clusters come back as members, so weak
        # matches never put another case's facts into this dossier.
        registered = self.registry.register(seed, found, now=now)
        member_ids = registered["member_ids"]
        rejected_articles = registered["rejected_article_ids"]
        topic = TopicGate(found["rare"])
        sheets = self.fact_sheets.latest_for_clusters(member_ids)

        raw, dropped = [], {}
        for cluster_id in member_ids:  # seed first: its wording wins a duplicate
            sheet = sheets.get(cluster_id)
            if not sheet:
                continue
            for confirmed, bucket in (
                (True, sheet.get("confirmed_facts") or []),
                (False, sheet.get("single_source_facts") or []),
            ):
                for fact in bucket:
                    sentence = (fact.get("sentence") or "").strip()
                    if not sentence:
                        continue
                    source_ids = [str(i) for i in fact.get("citation_source_item_ids") or []]
                    if source_ids and all(i in rejected_articles for i in source_ids):
                        dropped["rejected_article"] = dropped.get("rejected_article", 0) + 1
                        continue
                    problem = structural_problem(sentence)
                    if problem:
                        dropped[problem] = dropped.get(problem, 0) + 1
                        continue
                    raw.append(
                        {
                            "cluster_id": cluster_id,
                            "fact_id": fact.get("fact_id"),
                            "source_item_ids": source_ids,
                            "sentence": sentence,
                            "confirmed": confirmed,
                            "on_topic": topic.is_on_topic(sentence),
                            "slots": classify_fact(sentence),
                        }
                    )
        # Round two: one entry per claim, however many clusters repeat it.
        facts = consolidate(raw)

        coverage, gaps = [], []
        for slot in SLOTS:
            refs = [
                {"cluster_id": f["cluster_id"], "fact_id": f["fact_id"]}
                for f in facts
                if slot.slot_id in f["slots"]
            ]
            gap = slot.required and len(refs) < slot.min_facts
            if gap:
                gaps.append(slot.slot_id)
            coverage.append(
                {
                    "slot_id": slot.slot_id,
                    "label": slot.label,
                    "required": slot.required,
                    "min_facts": slot.min_facts,
                    "count": len(refs),
                    "gap": gap,
                    "gap_strategy": slot.gap_strategy if gap else None,
                    "fact_refs": refs,
                }
            )

        return {
            "case_id": registered["case_id"],
            "seed_cluster_id": seed["cluster_id"],
            "title": seed.get("canonical_title"),
            "category_id": seed.get("category_id"),
            "seed_last_activity_at": seed.get("last_activity_at"),
            "related": found["links"],  # strong and weak, each with confidence
            "link_reason": found["reason"],
            "member_cluster_ids": member_ids,
            "dropped": dropped,
            "raw_fact_count": len(raw),
            "fact_count": len(facts),
            "word_count": sum(len(f["sentence"].split()) for f in facts),
            "facts": facts,
            "coverage": coverage,
            "gaps": gaps,
            "ready": not gaps,
            "version": DOSSIER_VERSION,
            "built_at": now,
        }
