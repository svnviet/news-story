"""One tick of the autonomous per-category video publisher.

Run on a schedule (cron/systemd timer) at a short interval, e.g. every 5
minutes -- see pipeline/auto_publish/worker.py for what a tick actually
does and why it's non-blocking (no thread, no long poll loop) by design.
"""

from repositories import ensure_indexes
from pipeline.auto_publish import AutoPublishWorker
from services.story_api_services import StoryApiServices
from settings.db import get_db


def main():
    db = get_db("core")
    ensure_indexes(db)
    pipeline = StoryApiServices(db)
    counters = AutoPublishWorker(pipeline, db).run()
    print(f"Auto-publish worker done: {counters}")


if __name__ == "__main__":
    main()
