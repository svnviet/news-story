"""Creates the weekly recap draft on schedule, in-process -- same model as
services/group_proposal_worker_loop.py. The loop only calls
RecapGroupService.trigger_weekly (idempotent per ISO week); it never builds a
video, and it sends to vimo-ai only when RECAP_AUTO_SEND is on."""

import asyncio
import logging
from datetime import datetime, timezone

from services.observability import telemetry
from services.recap_group_service import VN_TZ, previous_week

logger = logging.getLogger(__name__)


def weekly_trigger_due(now, weekday, hour):
    """True once this week's trigger time has passed (Vietnam time). Later days
    of the week count as due too, so a service that was down on the trigger day
    still creates the draft when it comes back."""
    local = now.astimezone(VN_TZ)
    return (local.weekday(), local.hour) >= (weekday, hour)


def run_weekly_tick(service, *, weekday, hour, auto_send, now=None):
    """One check. Returns a small dict for the log, or None when nothing is due."""
    now = now or datetime.now(timezone.utc)
    if not weekly_trigger_due(now, weekday, hour):
        return None
    week = previous_week(now)
    if service.groups.get_by_week(week):
        return None
    result = service.trigger_weekly(week=week, now=now)
    group = result["group"]
    summary = {
        "week": week,
        "group_id": group["group_id"],
        "items": len(group["items"]),
        "skipped": len(result["skipped"]),
        "sent": False,
    }
    if auto_send:
        service.send(group["group_id"])
        summary["sent"] = True
    return summary


async def run_recap_weekly_forever(service, config):
    while True:
        try:
            now = datetime.now(timezone.utc)
            week = previous_week(now)
            due = weekly_trigger_due(
                now, config.RECAP_WEEKLY_WEEKDAY, config.RECAP_WEEKLY_HOUR
            ) and not service.groups.get_by_week(week)
            if due:
                with telemetry.cycle("recap-weekly", week=week):
                    summary = await asyncio.to_thread(
                        run_weekly_tick,
                        service,
                        weekday=config.RECAP_WEEKLY_WEEKDAY,
                        hour=config.RECAP_WEEKLY_HOUR,
                        auto_send=config.RECAP_AUTO_SEND,
                        now=now,
                    )
                    logger.info("[recap-weekly] %s", summary)
        except Exception:
            logger.exception("[recap-weekly] cycle failed")
        await asyncio.sleep(config.RECAP_WEEKLY_CHECK_INTERVAL_SECONDS)
