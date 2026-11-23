"""Runs one policy cycle (policy.main.run_once) on an interval, in-process --
same model as services/group_proposal_worker_loop.py."""

import asyncio
import logging

from policy.main import run_once
from services.observability import telemetry

logger = logging.getLogger(__name__)


async def run_policy_worker_forever(db, interval_seconds, gov_clusters=False):
    while True:
        try:
            with telemetry.cycle("policy"):
                result = await asyncio.to_thread(run_once, db, gov_clusters)
                logger.info("[policy] %s", result)
        except Exception:
            logger.exception("[policy] worker cycle failed")
        await asyncio.sleep(interval_seconds)
