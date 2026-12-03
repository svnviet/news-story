"""What a vimo-ai webhook does in this service.

A webhook is only a nudge: nothing in the payload is trusted for state. Each
handler takes the id from the payload and re-reads the real state from vimo-ai
through the same code the background poll uses, so a late, duplicated, reordered
or forged-but-signed event cannot move anything to a wrong state, and handling
the same event twice is harmless.

  composition.*    -> refresh the recap group that owns the composition
  video_project.*  -> make sure a cluster video that is still GENERATING has a
                      poller attached (the existing poll then finishes it)
"""

import logging

log = logging.getLogger("story_api.webhooks")


class VimoWebhookHandlers:
    def __init__(self, recap_groups, video_jobs, publisher):
        self.recap_groups = recap_groups
        self.video_jobs = video_jobs
        self.publisher = publisher

    def register(self, dispatcher, source="vimo"):
        dispatcher.register(source, "composition.", self.on_composition)
        dispatcher.register(source, "video_project.", self.on_video_project)

    def on_composition(self, event):
        composition_id = (event.get("data") or {}).get("composition_id") or (
            event.get("resource_id") if event.get("resource_type") == "composition" else None
        )
        if not composition_id:
            return {"handled": False, "reason": "missing_composition_id"}
        group = self.recap_groups.find_by_composition(composition_id)
        if not group:
            return {"handled": False, "reason": "unknown_composition"}
        refreshed = self.recap_groups.refresh_status(group["group_id"])
        log.info(
            "webhook %s: recap group %s is %s",
            event["type"], group["group_id"], refreshed["status"],
        )
        return {"handled": True, "group_id": group["group_id"], "status": refreshed["status"]}

    def on_video_project(self, event):
        project_id = (event.get("data") or {}).get("video_project_id") or (
            event.get("resource_id") if event.get("resource_type") == "video_project" else None
        )
        if not project_id:
            return {"handled": False, "reason": "missing_video_project_id"}
        job = self.video_jobs.collection.find_one({"vimo_project_id": project_id})
        if not job:
            return {"handled": False, "reason": "unknown_video_project"}
        if job.get("status") != "GENERATING":
            return {"handled": True, "action": "none", "cluster_id": job["cluster_id"]}
        # _run_poll skips a cluster that already has a live poller, so this is safe to repeat.
        self.publisher.continue_polling(
            job["cluster_id"], project_id, job.get("video_generation_id")
        )
        return {"handled": True, "action": "poll_attached", "cluster_id": job["cluster_id"]}
