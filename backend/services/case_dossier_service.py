
class CaseDossierClusterNotFound(Exception):
    pass


class CaseDossierService:
    """Read/refresh side of pipeline/legal_case/ for the API: the scheduled
    LegalCaseDossierWorker builds dossiers; this returns the stored one, or
    builds it on demand for a cluster the worker has not reached yet."""

    def __init__(self, clusters, dossiers, builder, cases=None, links=None):
        self.clusters = clusters
        self.dossiers = dossiers
        self.builder = builder
        self.cases = cases
        self.links = links

    def case_links(self, cluster_id: str) -> dict:
        """The case a cluster belongs to with its cluster and article links
        (the mapping table), for review and for the StoryPlan builder."""
        cluster = self.clusters.get(cluster_id)
        if not cluster:
            raise CaseDossierClusterNotFound(cluster_id)
        case_id = cluster.get("case_id") or next(
            iter(self.links.find_case_ids("cluster", cluster_id)), None
        )
        case = self.cases.get(case_id) if case_id else None
        if not case:
            return {"case": None, "clusters": [], "articles": []}
        return {
            "case": case,
            "clusters": self.links.list_for_case(case["case_id"], kind="cluster"),
            "articles": self.links.list_for_case(case["case_id"], kind="article"),
        }

    def set_link_status(self, case_id, kind, ref_id, status) -> bool:
        """A person's decision (confirmed / rejected / auto) on one link;
        rebuilds never overwrite confirmed or rejected."""
        return self.links.set_status(case_id, kind, ref_id, status)

    def get(self, cluster_id: str, refresh: bool = False) -> dict:
        seed = self.clusters.get(cluster_id)
        if not seed:
            raise CaseDossierClusterNotFound(cluster_id)
        stored = None if refresh else (
            self.dossiers.get(cluster_id) or self.dossiers.find_covering(cluster_id)
        )
        if stored:
            return stored
        return self.dossiers.save(self.builder.build(seed))

    def list(self, ready: bool | None = None, limit: int = 50) -> list[dict]:
        rows = self.dossiers.list(ready=ready, limit=limit)
        # The list view carries coverage, not the fact bodies.
        return [
            {k: v for k, v in row.items() if k not in ("facts",)}
            | {"coverage": [{k: v for k, v in c.items() if k != "fact_refs"} for c in row["coverage"]]}
            for row in rows
        ]
