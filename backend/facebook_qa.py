"""Read-only report: which finished videos could go to Facebook as a Reel?

    python facebook_qa.py [--limit 30] [--cluster ID] [--api http://127.0.0.1:8003]

Creates no publication job and writes nothing.
"""

import argparse
import logging
import sys
from collections import Counter

import requests

from pipeline.video.facebook_readiness import check_facebook_reel, probe_url
from pipeline.video.youtube_metadata import (
    build_facebook_caption,
    thumbnail_url_for,
    video_title_for,
)
from settings import Config
from settings.db import client

READY = ["VIDEO_READY", "PUBLISHED", "UPLOAD_FAILED"]


def facebook_channels():
    base = Config.YB_INTEGRATION_URL.rstrip("/")
    found = []
    for account in requests.get(f"{base}/accounts", timeout=30).json():
        if account.get("platform") != "facebook" or not account.get("is_active"):
            continue
        url = f"{base}/accounts/{account['account_id']}/channels"
        found += [c["channel_id"] for c in requests.get(url, timeout=30).json() if c.get("is_active")]
    return found


def main():
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--limit", type=int, default=30)
    parser.add_argument("--cluster")
    parser.add_argument("--api", default="http://127.0.0.1:8003")
    args = parser.parse_args()
    logging.disable(logging.INFO)

    channels = facebook_channels()
    print(f"Facebook channels connected: {', '.join(channels) or 'NONE'}")

    db = client[Config.DB_TARGETS["core"]["name"]]
    query = {"status": {"$in": READY}}
    if args.cluster:
        query["cluster_id"] = args.cluster
    jobs = list(db["cluster_video_jobs"].find(query).sort("completed_at", -1).limit(args.limit))
    headers = {"X-Story-Api-Token": Config.STORY_API_TOKEN} if Config.STORY_API_TOKEN else {}

    passed, reasons = 0, Counter()
    for job in jobs:
        cluster_id = job["cluster_id"]
        cluster = db["story_clusters"].find_one({"cluster_id": cluster_id}) or {}
        description = build_facebook_caption(job, entities=cluster.get("entities"))
        title = (job.get("seo_overrides") or {}).get("title") or video_title_for(cluster, job)
        size, video, probe_error = None, None, None
        url = f"{args.api.rstrip('/')}/story-intelligence/clusters/{cluster_id}/video/file"
        try:
            video, size = probe_url(url, headers)
        except (requests.RequestException, ValueError, KeyError) as exc:
            probe_error = type(exc).__name__
        result = check_facebook_reel(
            job, title=title, description=description,
            thumbnail_url=thumbnail_url_for(job), video=video, actual_size=size,
        )
        passed += result["passed"]
        reasons.update(result["errors"] + result["warnings"])
        frame = f"{video['width']}x{video['height']} {video['duration_seconds']:.0f}s" if video else probe_error
        print(f"{'PASS' if result['passed'] else 'FAIL'} {cluster_id} "
              f"[{job.get('template_id')}] {frame}: {'; '.join(result['errors']) or 'ok'}")

    print(f"\n{passed}/{len(jobs)} passed. Issues (errors and warnings):")
    for reason, count in reasons.most_common(12):
        print(f"  {count:3d}  {reason}")
    return 0 if jobs and passed == len(jobs) and channels else 1


if __name__ == "__main__":
    sys.exit(main())
