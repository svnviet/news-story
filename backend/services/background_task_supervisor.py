"""Keeps one of api/app.py's forever-loops alive.

An exception that escapes ``asyncio.create_task(loop())`` ends that task
without a log line (the traceback only surfaces if the task object is
garbage-collected), so a background loop could stop for days while the HTTP
API kept answering: clustering did after 2026-11-04, auto-publish after
2026-11-06. This restarts the loop and logs why it stopped."""

import asyncio
import logging

logger = logging.getLogger(__name__)


async def run_supervised(name, make_loop, *, restart_delay_seconds=60):
    while True:
        try:
            await make_loop()
            logger.error("[%s] loop returned; restarting", name)
        except asyncio.CancelledError:
            raise
        except Exception:
            logger.exception(
                "[%s] loop crashed; restarting in %ss", name, restart_delay_seconds
            )
        await asyncio.sleep(restart_delay_seconds)
