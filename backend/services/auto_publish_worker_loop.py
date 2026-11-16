"""Runs AutoPublishWorker.run() on an interval, in-process -- same model as
services/story_pipeline_worker_loop.py, so enabling auto-publish (the
/auto-publish settings page) doesn't require a separate cron/systemd timer
on top of story-api: starting story-api is enough."""

import asyncio
import logging

from pipeline.auto_publish import AutoPublishWorker
from services.video_publish_service import VideoPublishService
from settings import Config
from services.observability import telemetry

logger = logging.getLogger(__name__)


async def run_auto_publish_worker_forever(
    pipeline, db, interval_seconds, *, wakeup=None
):
    worker = AutoPublishWorker(pipeline, db)
    publisher = VideoPublishService(pipeline, db)
    wakeup = wakeup or asyncio.Event()
    while True:
        try:
            with telemetry.cycle("video-reconcile"):
                reconciled = await asyncio.to_thread(
                    publisher.reconcile_generating, Config.VIMO_MAX_RENDER_SECONDS
                )
                if any(reconciled.values()):
                    logger.info("[video-reconcile] %s", reconciled)
        except Exception:
            logger.exception("[video-reconcile] cycle failed")
        try:
            with telemetry.cycle("auto-publish"):
                counters = await asyncio.to_thread(worker.run)
                logger.info("[auto-publish] %s", counters)
        except Exception:
            logger.exception("[auto-publish] worker cycle failed")
        # Woken early by the slot "run now" endpoint so the button takes
        # effect immediately instead of waiting out the interval.
        try:
            await asyncio.wait_for(wakeup.wait(), timeout=interval_seconds)
        except TimeoutError:
            pass
        finally:
            wakeup.clear()
