class TrendService:
    def __init__(self, clusters, memberships, calculator):
        self.clusters, self.memberships, self.calculator = (
            clusters,
            memberships,
            calculator,
        )

    def recalculate(self, cluster_id: str) -> dict:
        cluster = self.clusters.get(cluster_id)
        members = self.memberships.list_for_cluster(cluster_id, include_items=True)
        trend = self.calculator.calculate(
            members,
            cluster.get("category_id"),
            cluster.get("trend", {}).get("score", 0),
            google_trends_score=(cluster.get("google_trends") or {}).get(
                "signal_score", 0
            ),
        )
        if not cluster.get("trend_eligible", True):
            trend.update(
                score=0.0,
                level="normal",
                score_change=round(-cluster.get("trend", {}).get("score", 0), 2),
            )
        self.clusters.update(cluster_id, {"trend": trend})
        return trend
