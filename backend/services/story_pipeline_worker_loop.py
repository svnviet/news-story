"""Run scheduled submission and the single StoryPipelineWorker loop."""

import asyncio
import logging

from pipeline.story_pipeline_worker import StoryPipelineWorker
from repositories import ensure_indexes
from services.scheduled_job_submitter import ScheduledJobSubmitter

logger = logging.getLogger(__name__)


async def run_story_pipeline_worker_forever(
    db, interval_seconds, *, facts_service=None, wakeup=None, limit=100
):
    await asyncio.to_thread(ensure_indexes, db)
    scheduled = ScheduledJobSubmitter(db)
    worker = StoryPipelineWorker(db, facts_service=facts_service)
    wakeup = wakeup or asyncio.Event()
    while True:
        try:
            submitted = await asyncio.to_thread(scheduled.submit_pending_items, limit)
            processed = await asyncio.to_thread(worker.process_queued_jobs, limit)
            logger.info(
                "[story-pipeline] submitted=%s processed=%s", submitted, processed
            )
        except Exception:
            logger.exception("[story-pipeline] worker cycle failed")
        try:
            await asyncio.wait_for(wakeup.wait(), timeout=interval_seconds)
        except TimeoutError:
            pass
        finally:
            wakeup.clear()
