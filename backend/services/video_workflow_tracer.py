"""Traces one video generation as an OBS workflow ("news-video") with steps
script -> render -> upload.

The pipeline hops between request threads, poll threads, auto-publish ticks
and restarts, so nothing is held in memory: the run id is the
video_generation_id, the trace id is derived from it, and the attempt number
of a step lives on the generation document (VideoJobRepository.bump_trace_attempt).
Any thread or process can therefore continue the same run.

Driven by VideoJobRepository's transition events (the one place every path --
routes, poll threads, auto-publish, resume_pending -- goes through), so the
business code is untouched. A retry is the next attempt of the same step.
"""

import contextlib
import hashlib
import logging

from repositories.video_job_repository import SCRIPT_PHASE_STAGES
from services.observability import Telemetry, telemetry

logger = logging.getLogger(__name__)

WORKFLOW_ID = "news-video"
WORKFLOW_NAME = "news-video-pipeline"


def trace_id_for(run_id: str) -> str:
    return hashlib.sha256(f"trace:{run_id}".encode()).hexdigest()[:32]


def correlation_id_for(run_id: str) -> str:
    return f"corr-{hashlib.sha256(f'corr:{run_id}'.encode()).hexdigest()[:16]}"


def run_context(run_id):
    """Context for code that works on one generation from a thread that has
    none (poll threads, auto-publish ticks): outgoing HttpServiceClient calls
    then carry this run's trace and workflow ids to vimo-ai and
    yb-integration, and its log lines carry them too. No-op when OBS is off."""
    if not run_id or not telemetry.enabled:
        return contextlib.nullcontext()
    from svn_obskit import use_context

    return use_context(
        trace_id=trace_id_for(run_id),
        correlation_id=correlation_id_for(run_id),
        workflow_id=WORKFLOW_ID,
        workflow_name=WORKFLOW_NAME,
        workflow_run_id=run_id,
    )


class VideoWorkflowTracer:
    def __init__(self, telemetry_: Telemetry | None = None):
        self.telemetry = telemetry_ or telemetry

    def on_event(self, event: dict) -> None:
        """Repository listener. Never raises."""
        tracker = self.telemetry.tracker()
        run_id = event.get("video_generation_id")
        if tracker is None or not run_id:
            return
        try:
            self._handle(tracker, run_id, event)
        except Exception:
            logger.debug("video workflow trace failed", exc_info=True)

    # -- internals ----------------------------------------------------------

    def _handle(self, tracker, run_id, event):
        from svn_obskit import use_context

        name = event["event"]
        with use_context(
            trace_id=trace_id_for(run_id), correlation_id=correlation_id_for(run_id)
        ):
            if name == "generating":
                run = tracker.start_workflow(
                    WORKFLOW_NAME,
                    workflow_id=WORKFLOW_ID,
                    run_id=run_id,
                    input_metadata={"cluster_id": event["cluster_id"]},
                )
                self._start(tracker, run, "script", event)
                return
            run = self._run(tracker, run_id)
            if name == "script_ready":
                self._done(tracker, run, "script", event)
            elif name == "script_approved":
                self._start(tracker, run, "render", event)
            elif name == "video_ready":
                self._done(tracker, run, "render", event)
            elif name == "retrying":
                self._start(tracker, run, self._step_for(event.get("stage")), event)
            elif name == "uploading":
                self._start(tracker, run, "upload", event)
            elif name == "published":
                self._done(tracker, run, "upload", event)
                tracker.complete_workflow(
                    run, {"youtube_url": event.get("youtube_url")}
                )
            elif name in ("failed", "upload_failed"):
                step = (
                    "upload" if name == "upload_failed" else self._step_for(event.get("stage"))
                )
                error = {"message": str(event.get("error") or "")[:500]}
                tracker.fail_step(self._handle_for(run, step, event), error)
                tracker.fail_workflow(run, error)

    @staticmethod
    def _step_for(stage):
        return "script" if stage is None or stage in SCRIPT_PHASE_STAGES else "render"

    @staticmethod
    def _run(tracker, run_id):
        return tracker.attach(
            WORKFLOW_ID,
            run_id,
            trace_id=trace_id_for(run_id),
            correlation_id=correlation_id_for(run_id),
        )

    @staticmethod
    def _start(tracker, run, step, event):
        attempt = event["bump_attempt"](step)
        tracker.start_step(run, step, attempt_number=attempt)

    def _done(self, tracker, run, step, event):
        tracker.complete_step(self._handle_for(run, step, event))

    @staticmethod
    def _handle_for(run, step, event):
        from svn_obskit import StepHandle

        return StepHandle(
            step_id=step,
            name=step,
            workflow_id=run.workflow_id,
            run_id=run.id,
            attempt_number=event["current_attempt"](step),
            trace_id=run.trace_id,
            correlation_id=run.correlation_id,
            workflow_name=WORKFLOW_NAME,
        )
