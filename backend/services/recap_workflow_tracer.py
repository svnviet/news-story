"""Traces one weekly recap as an OBS workflow ("news-recap") with the steps
select -> review -> render.

  select   the weekly trigger (or a manual create) picks the stories
  review   the draft group waits for a person to merge/reorder and send it
  render   vimo-ai builds the video from the existing scripts and TTS

The steps happen in different requests, loop ticks and days apart, so nothing
is held in memory: the run id is the recap group id, the trace id is derived
from it, and the attempt number is derived from the group (a reopen after a
failed/cancelled/completed composition is the next attempt of review and
render; `vimo_history` holds one row per earlier composition). Any thread or
process can therefore continue the same run.

RecapGroupService calls these hooks. Every hook swallows its own errors: OBS
must never change what the recap does. Inert when OBS is not configured.
"""

import contextlib
import hashlib
import logging

from services.observability import Telemetry, telemetry

logger = logging.getLogger(__name__)

WORKFLOW_ID = "news-recap"
WORKFLOW_NAME = "news-recap-pipeline"


def trace_id_for(run_id: str) -> str:
    return hashlib.sha256(f"trace:{run_id}".encode()).hexdigest()[:32]


def correlation_id_for(run_id: str) -> str:
    return f"corr-{hashlib.sha256(f'corr:{run_id}'.encode()).hexdigest()[:16]}"


def _attempt(group) -> int:
    return len(group.get("vimo_history") or []) + 1


class NullRecapTracer:
    """No telemetry (tests, or a service built without one)."""

    def context(self, run_id):
        return contextlib.nullcontext()

    def select_started(self, run_id, week=None):
        pass

    def select_failed(self, run_id, error):
        pass

    def selected(self, group, skipped=0):
        pass

    def sent(self, group):
        pass

    def completed(self, group):
        pass

    def failed(self, group, message):
        pass

    def cancelled(self, group):
        pass

    def reopened(self, group):
        pass

    def abandoned(self, group, reason):
        pass


class RecapWorkflowTracer(NullRecapTracer):
    def __init__(self, telemetry_: Telemetry | None = None):
        self.telemetry = telemetry_ or telemetry

    def context(self, run_id):
        """Context for outgoing calls about this recap (to vimo-ai), so they
        carry its trace and workflow ids and vimo-ai can continue the run."""
        if not run_id or not self.telemetry.enabled:
            return contextlib.nullcontext()
        from svn_obskit import use_context

        return use_context(
            trace_id=trace_id_for(run_id),
            correlation_id=correlation_id_for(run_id),
            workflow_id=WORKFLOW_ID,
            workflow_name=WORKFLOW_NAME,
            workflow_run_id=run_id,
        )

    # -- hooks ------------------------------------------------------------

    def select_started(self, run_id, week=None):
        def go(tracker):
            run = tracker.start_workflow(
                WORKFLOW_NAME,
                workflow_id=WORKFLOW_ID,
                run_id=run_id,
                input_metadata={"week": week} if week else {"mode": "manual"},
            )
            tracker.start_step(run, "select", attempt_number=1)

        self._safe(run_id, go)

    def select_failed(self, run_id, error):
        def go(tracker):
            run = self._run(tracker, run_id)
            err = {"message": str(error)[:500]}
            tracker.fail_step(self._step(run, "select", 1), err)
            tracker.fail_workflow(run, err)

        self._safe(run_id, go)

    def selected(self, group, skipped=0):
        def go(tracker):
            run = self._run(tracker, group["group_id"])
            tracker.complete_step(
                self._step(run, "select", 1),
                {"items": len(group["items"]), "skipped": skipped, "week": group.get("week")},
            )
            tracker.start_step(run, "review", attempt_number=1)

        self._safe(group["group_id"], go)

    def sent(self, group):
        def go(tracker):
            run = self._run(tracker, group["group_id"])
            n = _attempt(group)
            tracker.complete_step(self._step(run, "review", n), {"items": len(group["items"])})
            tracker.start_step(run, "render", attempt_number=n)

        self._safe(group["group_id"], go)

    def completed(self, group):
        def go(tracker):
            run = self._run(tracker, group["group_id"])
            tracker.complete_step(self._step(run, "render", _attempt(group)))
            tracker.complete_workflow(
                run, {"composition_id": group["vimo"].get("composition_id")}
            )

        self._safe(group["group_id"], go)

    def failed(self, group, message):
        def go(tracker):
            run = self._run(tracker, group["group_id"])
            err = {"message": str(message or "composition failed")[:500]}
            tracker.fail_step(self._step(run, "render", _attempt(group)), err)
            tracker.fail_workflow(run, err)

        self._safe(group["group_id"], go)

    def cancelled(self, group):
        def go(tracker):
            run = self._run(tracker, group["group_id"])
            tracker.fail_step(
                self._step(run, "render", _attempt(group)), {"message": "cancelled"}
            )
            tracker.cancel_workflow(run)

        self._safe(group["group_id"], go)

    def reopened(self, group):
        """`group` is the reopened draft, so its history already counts the
        composition that was just closed: this is the next attempt."""
        def go(tracker):
            run = self._run(tracker, group["group_id"])
            tracker.start_step(run, "review", attempt_number=_attempt(group))

        self._safe(group["group_id"], go)

    def abandoned(self, group, reason):
        """A draft that will never be sent (merged into another group)."""
        def go(tracker):
            run = self._run(tracker, group["group_id"])
            tracker.fail_step(
                self._step(run, "review", _attempt(group)), {"message": reason}
            )
            tracker.cancel_workflow(run)

        self._safe(group["group_id"], go)

    # -- internals --------------------------------------------------------

    def _safe(self, run_id, action):
        tracker = self.telemetry.tracker()
        if tracker is None or not run_id:
            return
        try:
            from svn_obskit import use_context

            with use_context(
                trace_id=trace_id_for(run_id), correlation_id=correlation_id_for(run_id)
            ):
                action(tracker)
        except Exception:
            logger.debug("recap workflow trace failed", exc_info=True)

    @staticmethod
    def _run(tracker, run_id):
        return tracker.attach(
            WORKFLOW_ID,
            run_id,
            trace_id=trace_id_for(run_id),
            correlation_id=correlation_id_for(run_id),
        )

    @staticmethod
    def _step(run, name, attempt):
        from svn_obskit import StepHandle

        return StepHandle(
            step_id=name,
            name=name,
            workflow_id=run.workflow_id,
            run_id=run.id,
            attempt_number=attempt,
            trace_id=run.trace_id,
            correlation_id=run.correlation_id,
            workflow_name=WORKFLOW_NAME,
        )
