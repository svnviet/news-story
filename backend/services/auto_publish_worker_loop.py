"""Runs AutoPublishWorker.run() on an interval, in-process -- same model as
services/story_pipeline_worker_loop.py, so enabling auto-publish (the
/auto-publish settings page) doesn't require a separate cron/systemd timer
on top of story-api: starting story-api is enough."""

import asyncio
import logging

from pipeline.auto_publish import AutoPublishWorker

logger = logging.getLogger(__name__)


async def run_auto_publish_worker_forever(pipeline, db, interval_seconds):
    worker = AutoPublishWorker(pipeline, db)
    while True:
        try:
            counters = await asyncio.to_thread(worker.run)
            logger.info("[auto-publish] %s", counters)
        except Exception:
            logger.exception("[auto-publish] worker cycle failed")
        await asyncio.sleep(interval_seconds)
