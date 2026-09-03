from fastapi import APIRouter
from pydantic import BaseModel

from .responses import MongoJSONResponse


class AddMembershipRequest(BaseModel):
    source_item_id: str


def create_verification_router(pipeline) -> APIRouter:
    router = APIRouter()

    def refresh_changed_clusters(*cluster_ids: str) -> None:
        """Restart the durable pipeline for every cluster whose membership changed."""
        for affected_cluster_id in dict.fromkeys(cluster_ids):
            if affected_cluster_id:
                pipeline.jobs.submit_cluster_refresh(affected_cluster_id, force=True)
        pipeline.wake_pipeline_worker()

    @router.post("/story-intelligence/clusters/{cluster_id}/verification/recalculate")
    def recalculate_verification(cluster_id: str):
        # Also refreshes category_id/keywords/entities/representative
        # (recalculate_cluster_metadata) -- a member's own category_id can be
        # reclassified by news-collection after it already joined this
        # cluster, and that only otherwise propagates when the same article
        # gets reprocessed via process_source_item. This is the one button
        # already on the cluster page a human would reach for to "fix this
        # cluster now", so it does both instead of adding a second one.
        pipeline.cluster_service.recalculate_cluster_metadata(cluster_id)
        result = pipeline.cluster_service.evaluate_cluster(cluster_id)
        # Persist clustering.review_required the same way the durable
        # VerificationWorker does (pipeline/verification/worker.py) -- this
        # is the ONLY field pipeline/auto_publish/selector.py checks before
        # a cluster is eligible for auto-publish. Previously this route only
        # returned the fresh result without saving it, so a cluster that
        # started review_required (e.g. an ambiguous initial merge) stayed
        # permanently excluded from auto-publish even after being cleaned up
        # and passing here -- clicking "Chạy lại kiểm tra" looked like it
        # fixed the cluster but silently didn't unblock anything.
        pipeline.clusters.update(
            cluster_id,
            {
                "clustering.verification": result,
                "clustering.review_required": result["review_required"],
                **(
                    {
                        "trend_eligible": False,
                        "trend.score": 0.0,
                        "trend.level": "normal",
                        "trend.suppressed_reason": "cluster_review_required",
                    }
                    if result["review_required"]
                    else {}
                ),
            },
        )
        if result["passed"]:
            pipeline.cluster_service.verify_and_enrich(cluster_id)
        return MongoJSONResponse(result)

    @router.get("/story-intelligence/source-items/search")
    def search_source_items(q: str = "", exclude_cluster_id: str | None = None):
        results = pipeline.sources.search(
            pipeline.memberships, q, exclude_cluster_id=exclude_cluster_id
        )
        return MongoJSONResponse(results)

    @router.post("/story-intelligence/clusters/{cluster_id}/memberships")
    def add_membership(cluster_id: str, body: AddMembershipRequest):
        old = pipeline.memberships.get_active_for_item(body.source_item_id)
        cluster = pipeline.cluster_service.move_item_between_clusters(
            body.source_item_id, cluster_id
        )
        old_cluster_id = old.get("cluster_id") if old else None
        if old_cluster_id != cluster_id:
            # A move changes two projections: the source cluster loses an
            # article and the target cluster gains it.
            refresh_changed_clusters(old_cluster_id, cluster_id)
        return MongoJSONResponse(cluster)

    @router.delete(
        "/story-intelligence/clusters/{cluster_id}/memberships/{source_item_id}"
    )
    def remove_membership(cluster_id: str, source_item_id: str):
        old = pipeline.memberships.get_active_for_item(source_item_id)
        cluster = pipeline.cluster_service.remove_item_from_cluster(source_item_id)
        # Use the membership record as the source of truth. This also keeps a
        # stale URL from refreshing the wrong cluster.
        refresh_changed_clusters((old or {}).get("cluster_id"))
        return MongoJSONResponse(cluster)

    return router
