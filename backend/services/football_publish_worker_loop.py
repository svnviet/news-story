"""Runs FootballPublishWorker.run() in-process, rescanning when the sports
service says the next video is due (see seconds_until_next_scan) -- same model
as services/auto_publish_worker_loop.py."""

import asyncio
import logging

from pipeline.football_publish import FootballPublishWorker
from services.observability import telemetry

logger = logging.getLogger(__name__)


async def run_football_publish_worker_forever(pipeline, db, config):
    worker = FootballPublishWorker(
        pipeline.sports_client,
        pipeline.youtube_client,
        db,
        public_url=config.STORY_API_PUBLIC_URL,
        max_uploads=config.FOOTBALL_PUBLISH_MAX_UPLOADS_PER_TICK,
    )
    while True:
        try:
            with telemetry.cycle("football-publish"):
                counters = await asyncio.to_thread(worker.run)
                if any(counters.values()):
                    logger.info("[football-publish] %s", counters)
        except Exception:
            logger.exception("[football-publish] worker cycle failed")
        delay = worker.seconds_until_next_scan(
            busy_seconds=config.FOOTBALL_PUBLISH_INTERVAL_SECONDS,
            idle_max_seconds=config.FOOTBALL_PUBLISH_IDLE_MAX_SECONDS,
        )
        await asyncio.sleep(delay)
