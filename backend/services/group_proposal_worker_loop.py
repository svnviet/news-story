"""Runs GroupProposalWorker.run() on an interval, in-process -- same model
as services/auto_publish_worker_loop.py, so cluster groups (pipeline/
grouping/) keep themselves proposed/resolved/reconciled without a separate
cron/systemd timer: starting story-api is enough."""

import asyncio
import logging

from pipeline.grouping.worker import GroupProposalWorker
from services.observability import telemetry

logger = logging.getLogger(__name__)


async def run_group_proposal_worker_forever(pipeline, interval_seconds):
    worker = GroupProposalWorker(
        pipeline.cluster_grouping,
        pipeline.clusters,
        pipeline.script_planner,
        pipeline.video_jobs,
        followup_matcher=pipeline.followup_matcher,
        topic_grouping=pipeline.topic_grouping,
        legal_case_worker=pipeline.legal_case_worker,
    )
    while True:
        try:
            with telemetry.cycle("group-proposal"):
                counters = await asyncio.to_thread(worker.run)
                logger.info("[group-proposal] %s", counters)
        except Exception:
            logger.exception("[group-proposal] worker cycle failed")
        await asyncio.sleep(interval_seconds)
