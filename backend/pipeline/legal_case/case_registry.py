"""Files a case's clusters and articles into the mapping table (case_links).

The finder (related_finder.py) proposes links; this decides which of them
count. Rules:
- The case has its own uuid (cases), reused when the seed already belongs to
  a case through a strong or confirmed link, so a different seed of the same
  case does not open a second one.
- Only STRONG cluster links (and ones a person confirmed) make a cluster a
  member whose facts are used. Weak links are stored for review only.
- A link a person rejected stays rejected on every rebuild; a confirmed one
  stays a member even when the finder no longer sees it.
- A found cluster that was merged into another is replaced by its target.
- Every member cluster's active articles (cluster_memberships) are stored as
  kind="article" rows, so a fact can be traced to the articles that state it."""

from datetime import datetime, timezone


class CaseRegistry:
    def __init__(self, cases, links, clusters, memberships):
        self.cases = cases
        self.links = links
        self.clusters = clusters
        self.memberships = memberships

    def register(self, seed: dict, found: dict, now: datetime | None = None) -> dict:
        """Persists the case + links for `seed` from a finder result and
        returns {"case_id", "member_ids" (seed first), "rejected_article_ids"}."""
        now = now or datetime.now(timezone.utc)
        case = self._case_for(seed, now)
        case_id = case["case_id"]
        stored = {
            row["ref_id"]: row for row in self.links.list_for_case(case_id, kind="cluster")
        }

        cluster_rows = [self._seed_row(seed)]
        for row in self._resolve_merged(found["links"], seed["cluster_id"]):
            cluster_rows.append({"kind": "cluster", "ref_id": row["cluster_id"], **row})

        members = [seed["cluster_id"]]
        for row in cluster_rows[1:]:
            prior = stored.get(row["ref_id"])
            if prior and prior.get("status") == "rejected":
                continue
            if row["confidence"] == "strong" or (prior and prior.get("status") == "confirmed"):
                members.append(row["ref_id"])
        for ref_id, prior in stored.items():  # confirmed, but the finder missed it now
            if prior.get("status") == "confirmed" and ref_id not in members:
                members.append(ref_id)

        article_rows = []
        weak_ids = {r["ref_id"] for r in cluster_rows if r["confidence"] == "weak"}
        by_id = {r["ref_id"]: r for r in cluster_rows}
        for cluster_id in members + [i for i in weak_ids if i not in members]:
            cluster_row = by_id.get(cluster_id) or stored.get(cluster_id) or {}
            for membership in self.memberships.list_for_cluster(cluster_id):
                article_rows.append(
                    {
                        "kind": "article",
                        "ref_id": str(membership["source_item_id"]),
                        "cluster_id": cluster_id,
                        "source_id": membership.get("source_id"),
                        "score": membership.get("similarity_score"),
                        "relation": cluster_row.get("relation", "same_case_news"),
                        "confidence": "strong" if cluster_id in members else "weak",
                        "reason": "member_of_cluster",
                    }
                )

        self.links.sync(case_id, [*cluster_rows, *article_rows], now=now)
        rejected_articles = {
            row["ref_id"]
            for row in self.links.list_for_case(case_id, kind="article", statuses=["rejected"])
        }
        self.clusters.set_case_id(members, case_id)
        self.cases.update(
            case_id,
            {
                "title": seed.get("canonical_title"),
                "link_reason": found.get("reason"),
                "updated_at": now,
            },
        )
        return {
            "case_id": case_id,
            "member_ids": members,
            "rejected_article_ids": rejected_articles,
        }

    def _case_for(self, seed, now):
        cluster_id = seed["cluster_id"]
        case = self.cases.get_by_seed(cluster_id)
        if case:
            return case
        for case_id in self.links.find_case_ids("cluster", cluster_id):
            case = self.cases.get(case_id)
            if case:
                return case
        return self.cases.create(cluster_id, seed.get("canonical_title"), now)

    @staticmethod
    def _seed_row(seed):
        return {
            "kind": "cluster",
            "ref_id": seed["cluster_id"],
            "cluster_id": seed["cluster_id"],
            "score": 1.0,
            "overlap": 0,
            "shared_tokens": [],
            "relation": "seed",
            "confidence": "strong",
            "category_id": seed.get("category_id"),
            "reason": "seed",
        }

    def _resolve_merged(self, rows, seed_id):
        """A found cluster that was merged away stands for its target."""
        docs = self.clusters.get_many([r["cluster_id"] for r in rows])
        resolved, seen = [], {seed_id}
        for row in rows:
            doc = docs.get(row["cluster_id"]) or {}
            target = row["cluster_id"]
            if doc.get("status") == "merged":
                target = doc.get("merged_into")
            if not target or target in seen:
                continue
            seen.add(target)
            resolved.append({**row, "cluster_id": target})
        return resolved
