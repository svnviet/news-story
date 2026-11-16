import asyncio
import logging

from services.observability import telemetry

logger = logging.getLogger(__name__)


async def run_google_trends_worker_forever(service, interval_seconds):
    while True:
        try:
            with telemetry.cycle("google-trends"):
                result = await asyncio.to_thread(service.sync)
                logger.info(
                    "[google-trends] geo=%s keywords=%s",
                    result["geo"],
                    result["count"],
                )
        except Exception:
            logger.exception("[google-trends] crawl failed")
        await asyncio.sleep(interval_seconds)
