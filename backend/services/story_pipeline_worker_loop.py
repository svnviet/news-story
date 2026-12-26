"""Run scheduled submission and the single StoryPipelineWorker loop."""

import asyncio
import logging

from pipeline.story_pipeline_worker import StoryPipelineWorker
from repositories import ensure_indexes
from services.scheduled_job_submitter import ScheduledJobSubmitter
from services.observability import telemetry

logger = logging.getLogger(__name__)


async def run_story_pipeline_worker_forever(
    db, interval_seconds, *, facts_service=None, wakeup=None, limit=100, gov_clusters=False
):
    wakeup = wakeup or asyncio.Event()
    # Setup is retried, not allowed to raise: an exception here used to end
    # this task silently, leaving clustering stopped with nothing in the log.
    while True:
        try:
            await asyncio.to_thread(ensure_indexes, db)
            scheduled = ScheduledJobSubmitter(db)
            worker = StoryPipelineWorker(db, facts_service=facts_service, gov_clusters=gov_clusters)
            break
        except Exception:
            logger.exception("[story-pipeline] setup failed; retrying in 60s")
            await asyncio.sleep(60)
    logger.info("[story-pipeline] started, interval=%ss", interval_seconds)
    while True:
        try:
            with telemetry.cycle("story-pipeline"):
                submitted = await asyncio.to_thread(
                    scheduled.submit_pending_items, limit
                )
                # Small clustering batch so verification/context are not starved
                # for ~50 min while a clustering backlog drains.
                processed = await asyncio.to_thread(
                    worker.process_queued_jobs, limit, clustering_limit=10
                )
                logger.info(
                    "[story-pipeline] submitted=%s processed=%s", submitted, processed
                )
            # Work was found: go straight to the next batch so a backlog
            # drains to completed/failed instead of waiting out the interval
            # between every 100 jobs.
            clustered = processed.get("clustering") or {}
            if clustered.get("completed", 0) + clustered.get("ineligible", 0) > 0:
                continue
        except Exception:
            logger.exception("[story-pipeline] worker cycle failed")
        try:
            await asyncio.wait_for(wakeup.wait(), timeout=interval_seconds)
        except TimeoutError:
            pass
        finally:
            wakeup.clear()
