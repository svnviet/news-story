"""Submit scheduled inputs, then process every Story pipeline queue once."""

import argparse

from pipeline.story_pipeline_worker import StoryPipelineWorker
from repositories import ensure_indexes
from services.scheduled_job_submitter import ScheduledJobSubmitter
from settings.db import get_db


def parse_args():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--limit", type=int, default=500)
    parser.add_argument("--max-attempts", type=int, default=3)
    return parser.parse_args()


def main():
    args = parse_args()
    db = get_db("core")
    ensure_indexes(db)
    submitted = ScheduledJobSubmitter(db).submit_pending_items(args.limit)
    processed = StoryPipelineWorker(
        db, max_attempts=args.max_attempts
    ).process_queued_jobs(args.limit)
    print(f"Story pipeline worker done: submitted={submitted} processed={processed}")


if __name__ == "__main__":
    main()
